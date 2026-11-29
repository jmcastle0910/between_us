"""소모임 개설, 게시판, 가입 승인 및 역할별 권한 처리."""
import hmac
import sqlite3
import secrets
import warnings
import unicodedata
from io import BytesIO
from contextlib import closing
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for, send_from_directory, jsonify
# 수정 부분 2·3: CSRF 토큰과 알림 번호의 공통 검증 함수를 불러온다.
from input_validation import csrf_matches, notification_cursor
from PIL import Image, ImageOps, UnidentifiedImageError

groups = Blueprint('groups', __name__)
CATEGORIES = {'meal':'밥 · 카페','study':'공부','book':'독서','game':'게임','exercise':'운동','walk':'산책','culture':'문화 · 취미','chat':'가벼운 대화'}
REJECTION_REASONS = {'full':'인원이 꽉 찼어요', 'stopping':'모임 활동 중지 예정이에요', 'schedule':'활동 시간과 맞지 않아요', 'conditions':'모임 참여 조건과 맞지 않아요', 'other':'기타 사유'}
WEEKDAYS = ('월요일','화요일','수요일','목요일','금요일','토요일','일요일')
MAX_IMAGES = 5
MAX_IMAGE_BYTES = 5 * 1024 * 1024
# 브라우저 accept 속성은 우회 가능하므로 서버가 확장자와 실제 이미지 형식을 모두 검사한다.
IMAGE_FORMATS = {'.jpg':'JPEG', '.jpeg':'JPEG', '.png':'PNG', '.webp':'WEBP'}
# 역할: owner=방장 / deputy=부관리자 / member=일반 멤버.
# memberships는 가입 상태, board_posts/post_images의 deleted는 복구 가능한 삭제 상태다.
SCHEMA = '''
CREATE TABLE IF NOT EXISTS gatherings (
 id INTEGER PRIMARY KEY, title TEXT NOT NULL, category TEXT NOT NULL,
 description TEXT NOT NULL, location TEXT NOT NULL, meeting TEXT NOT NULL,
 max_members INTEGER NOT NULL, owner_id TEXT NOT NULL, recurrence TEXT NOT NULL DEFAULT 'once',
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS memberships (
 group_id INTEGER NOT NULL REFERENCES gatherings(id), student_id TEXT NOT NULL,
 name TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'member', status TEXT NOT NULL,
 requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(group_id, student_id));
CREATE TABLE IF NOT EXISTS board_posts (
 id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL REFERENCES gatherings(id),
 author_id TEXT NOT NULL, author_name TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT, deleted INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS memberships_student ON memberships(student_id,status);
CREATE INDEX IF NOT EXISTS posts_group ON board_posts(group_id,deleted,id);
CREATE TABLE IF NOT EXISTS post_images (
 id INTEGER PRIMARY KEY, post_id INTEGER NOT NULL REFERENCES board_posts(id),
 filename TEXT NOT NULL UNIQUE, deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS notifications (
 id INTEGER PRIMARY KEY AUTOINCREMENT, recipient_id TEXT NOT NULL,
 group_id INTEGER NOT NULL REFERENCES gatherings(id), kind TEXT NOT NULL,
 message TEXT NOT NULL, created_at TEXT NOT NULL, read_at TEXT);
CREATE INDEX IF NOT EXISTS notifications_recipient ON notifications(recipient_id,read_at,id);
'''


def local_now():
    """호스트 시간대와 무관하게 한국 시간으로 활동 기간을 판단한다."""
    return datetime.now(ZoneInfo('Asia/Seoul')).replace(tzinfo=None)


def now_key():
    """일정 비교와 알림 기록에 쓰는 한국 시간 ISO 문자열(초 단위)."""
    return local_now().isoformat(timespec='seconds')


def connect():
    """DB 연결·스키마 보정. 반환된 연결은 호출자가 closing()으로 닫는다."""
    Path(current_app.instance_path).mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(Path(current_app.instance_path) / 'between_us.sqlite3', timeout=10)
    db.row_factory = sqlite3.Row
    # SQLite 기본 LOWER는 한글/유니코드 대소문자 정규화를 충분히 처리하지 못한다.
    db.create_function('search_text',1,lambda value:unicodedata.normalize('NFC',value or '').casefold(),deterministic=True)
    db.execute('PRAGMA foreign_keys=ON')
    db.executescript(SCHEMA)
    db.execute('BEGIN IMMEDIATE')
    # 기존 데이터는 보존하면서 새 필드만 추가한다. 최초 한 번만 보정한다.
    columns = {row['name'] for row in db.execute('PRAGMA table_info(gatherings)')}
    with db:
        for name, definition in {'ends_at':'TEXT', 'weekday':'INTEGER', 'meeting_time':'TEXT', 'activity_start':'TEXT', 'activity_end':'TEXT', 'deleted':'INTEGER NOT NULL DEFAULT 0'}.items():
            if name not in columns:
                # 컬럼명/정의는 코드 내부 고정 목록이다. 사용자 입력을 SQL에 붙이지 않는다.
                db.execute(f'ALTER TABLE gatherings ADD COLUMN {name} {definition}')
        if 'rejection_reason' not in {row['name'] for row in db.execute('PRAGMA table_info(memberships)')}:
            db.execute("ALTER TABLE memberships ADD COLUMN rejection_reason TEXT NOT NULL DEFAULT ''")
        if 'request_key' not in {row['name'] for row in db.execute('PRAGMA table_info(board_posts)')}:
            db.execute('ALTER TABLE board_posts ADD COLUMN request_key TEXT')
        if 'deleted' not in {row['name'] for row in db.execute('PRAGMA table_info(notifications)')}:
            db.execute('ALTER TABLE notifications ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0')
        # 기존 글은 NULL을 유지한다. 새 글은 계정/모임/제출 키 조합으로 중복 생성을 막는다.
        db.execute('CREATE UNIQUE INDEX IF NOT EXISTS posts_request_key ON board_posts(group_id,author_id,request_key) WHERE request_key IS NOT NULL')
        for row in db.execute('SELECT id,meeting,recurrence FROM gatherings WHERE ends_at IS NULL').fetchall():
            start = datetime.fromisoformat(row['meeting'])
            # 과거에는 종료일이 없었으므로 일회성은 당일, 매주는 시작일로부터 90일.
            end = (start + timedelta(days=90 if row['recurrence']=='weekly' else 0)).replace(hour=23,minute=59,second=59)
            db.execute('UPDATE gatherings SET ends_at=?,weekday=?,meeting_time=?,activity_start=?,activity_end=? WHERE id=?', (end.isoformat(timespec='seconds'),start.weekday(),start.strftime('%H:%M'),start.date().isoformat(),end.date().isoformat(),row['id']))
    return db


@groups.app_template_filter('meeting_label')
def meeting_label(group):
    """일회성 날짜 범위와 매주 요일·활동 기간을 읽기 쉬운 문구로 바꾼다."""
    if group['recurrence']=='weekly':
        return f"매주 {WEEKDAYS[group['weekday']]} {group['meeting_time']} · {group['activity_start']}–{group['activity_end']}"
    end_label = group['ends_at'][11:16] if group['meeting'][:10]==group['ends_at'][:10] else group['ends_at'][:16].replace('T',' ')
    return f"{group['meeting'].replace('T',' ')}–{end_label}"


@groups.before_request
def protect():
    """모임 Blueprint의 모든 요청에 로그인, 모든 POST에 CSRF 검사를 공통 적용한다."""
    if not session.get('student_id'):
        return redirect(url_for('login'))
    # 수정 부분 2: 모임 요청의 CSRF 검사 지점.
    if request.method == 'POST' and not csrf_matches(request.form.get('csrf_token',''), session.get('csrf_token','!')):
        abort(400, description='새로고침한 뒤 다시 시도해 주세요.')


def group_access(db, group_id, required=None):
    """삭제/종료 모임은 404, 승인되지 않았거나 역할이 맞지 않으면 403을 반환한다."""
    group = db.execute('SELECT * FROM gatherings WHERE id=?', (group_id,)).fetchone()
    if group is None or group['deleted'] or group['ends_at'] <= now_key():
        abort(404, description='삭제되었거나 활동 기간이 종료된 모임이에요.')
    member = db.execute('SELECT * FROM memberships WHERE group_id=? AND student_id=?', (group_id,session['student_id'])).fetchone()
    if required and (member is None or member['status'] != 'approved' or member['role'] not in required):
        abort(403, description='이 작업을 할 권한이 없어요.')
    return group, member


def listing(db, student_id=None, query='', category='', page=None):
    """활동 중인 모임만 조회하며 검색·카테고리·내 모임 조건을 바인딩한다."""
    sql = '''SELECT g.*, (SELECT COUNT(*) FROM memberships m WHERE m.group_id=g.id AND m.status='approved') member_count,
    (SELECT title FROM board_posts p WHERE p.group_id=g.id AND p.deleted=0 ORDER BY p.id DESC LIMIT 1) latest_title,
    (SELECT body FROM board_posts p WHERE p.group_id=g.id AND p.deleted=0 ORDER BY p.id DESC LIMIT 1) latest_body
    '''
    source=' FROM gatherings g'
    conditions=['g.deleted=0','g.ends_at>?']
    parameters=[now_key()]
    if student_id:
        source += ' JOIN memberships mine ON mine.group_id=g.id'
        conditions.extend(["mine.student_id=?","mine.status='approved'"])
        parameters.append(student_id)
    if category:
        conditions.append('g.category=?')
        parameters.append(category)
    if query:
        # 사용자 값은 SQL에 붙이지 않고 바인딩한다. LIKE의 %, _도 문자 그대로 검색한다.
        literal=unicodedata.normalize('NFC',query).casefold().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        conditions.append("search_text(g.title || ' ' || g.description || ' ' || g.location) LIKE ? ESCAPE '\\'")
        parameters.append('%'+literal+'%')
    # 위에서 정의한 고정 SQL 구문만 조합한다. 모든 사용자 값은 ?에 전달한다.
    where=' WHERE '+' AND '.join(conditions)
    if page is None:
        return db.execute(sql+source+where+' ORDER BY g.id DESC',parameters).fetchall()
    total=db.execute('SELECT COUNT(*)'+source+where,parameters).fetchone()[0]
    pagination=page_info(total,12,page)
    # 전체를 가져와 잘라내지 않고 해당 페이지의 레코드만 DB에서 조회한다.
    rows=db.execute(sql+source+where+' ORDER BY g.id DESC LIMIT ? OFFSET ?',parameters+[12,(pagination['page']-1)*12]).fetchall()
    return rows,pagination


def requested_page():
    """잘못된 페이지 입력은 1로, 유효 범위 밖의 페이지는 page_info에서 보정한다."""
    value=request.args.get('page','1').strip()
    try:
        return max(1,int(value)) if len(value)<=10 else 1
    except ValueError:
        return 1


def page_info(total,per_page,page):
    """페이지 개수와 최대 다섯 개 번호를 계산한다. 빈 목록도 현재 페이지는 1이다."""
    pages=max(1,(total+per_page-1)//per_page)
    page=min(max(1,page),pages)
    start=max(1,min(page-2,pages-4))
    return dict(total=total,page=page,pages=pages,per_page=per_page,numbers=list(range(start,min(pages,start+4)+1)))


def main_groups(query='',category='',page=1):
    """가입한 모임과 전체 활동 모임을 따로 조회하여 메인의 두 영역에 전달한다."""
    with closing(connect()) as db:
        db.execute('BEGIN')
        cards,pagination=listing(db,query=query,category=category,page=page)
        return listing(db,session['student_id']),cards,pagination


def personal_summary():
    """마이페이지 숫자는 삭제/종료 모임을 제외한 현재 가입·대기 상태로 계산한다."""
    with closing(connect()) as db:
        rows=db.execute('SELECT m.status,COUNT(*) AS count FROM memberships m JOIN gatherings g ON g.id=m.group_id WHERE m.student_id=? AND g.deleted=0 AND g.ends_at>? GROUP BY m.status',(session['student_id'],now_key())).fetchall()
    counts={row['status']:row['count'] for row in rows}
    return {'joined':counts.get('approved',0),'pending':counts.get('pending',0)}


def notify(db, group_id, recipients, kind, message):
    """작업과 같은 트랜잭션으로 저장하며 자신의 작업은 알리지 않는다."""
    # 수신자 중복 제거는 같은 호출 안에서만 적용된다. 반복 이벤트 방지는 각 작업의 상태 검사다.
    db.executemany('INSERT INTO notifications(recipient_id,group_id,kind,message,created_at) VALUES (?,?,?,?,?)',
                   [(recipient,group_id,kind,message,now_key()) for recipient in set(recipients) if recipient != session['student_id']])


def unread_state(db):
    """현재 계정의 전체/모임별 미확인 개수를 빨간 점 표시용으로 반환한다."""
    rows = db.execute('SELECT group_id,COUNT(*) AS count,MAX(id) AS last_id FROM notifications WHERE recipient_id=? AND deleted=0 AND read_at IS NULL GROUP BY group_id', (session['student_id'],)).fetchall()
    return {'count':sum(row['count'] for row in rows), 'groups':{str(row['group_id']):row['count'] for row in rows}, 'last_id':max((row['last_id'] for row in rows),default=0)}


@groups.app_context_processor
def notification_context():
    """공통 헤더에 알림 상태와 최초 커서를 주입한다. GET 자체로 읽음 처리하지 않는다."""
    if not session.get('student_id'):
        return {'notification_state':{'count':0,'groups':{},'last_id':0}}
    with closing(connect()) as db:
        state = unread_state(db)
        last_id = db.execute('SELECT COALESCE(MAX(id),0) FROM notifications WHERE recipient_id=?',(session['student_id'],)).fetchone()[0]
    return {'notification_state':state, 'notification_cursor':last_id}


def notification_item(row):
    """클라이언트에는 알림 표시 필드만 전달하고 다른 계정 정보는 제외한다."""
    return {'id':row['id'],'group_id':row['group_id'],'message':row['message'],'created_at':row['created_at'],'read':row['read_at'] is not None}


@groups.get('/api/notifications')
def notification_feed():
    """알림 목록·미확인 상태·커서 이후 소식을 반환한다. 외부 푸시가 아닌 폴링 방식이다."""
    # 수정 부분 3: 원문을 공통 목록 함수로 전달하여 잘못된 숫자도 검사한다.
    since = request.args.get('since')
    with closing(connect()) as db:
        db.execute('BEGIN')
        data=notification_snapshot(db,since)
    response = jsonify(data)
    response.headers['Cache-Control']='no-store'
    return response


def notification_snapshot(db,since=None):
    """조회·삭제 응답의 목록과 점을 같은 DB 스냅샷으로 제공한다. 삭제된 기록은 제외한다."""
    # 수정 부분 3: 조회·개별 삭제·전체 삭제 응답의 커서를 같은 기준으로 검사한다.
    since = notification_cursor(since)
    rows=db.execute('SELECT * FROM notifications WHERE recipient_id=? AND deleted=0 ORDER BY (read_at IS NULL) DESC,id DESC LIMIT 50',(session['student_id'],)).fetchall()
    # 삭제 전후로 커서가 뒤로 가지 않도록 마지막 ID는 삭제된 알림도 포함한다.
    newest=db.execute('SELECT COALESCE(MAX(id),0) FROM notifications WHERE recipient_id=?',(session['student_id'],)).fetchone()[0]
    new=db.execute('SELECT * FROM notifications WHERE recipient_id=? AND deleted=0 AND id>? ORDER BY id DESC LIMIT 10',(session['student_id'],max(0,since))).fetchall() if since is not None else []
    return dict(state=unread_state(db),items=[notification_item(row) for row in rows],new=[notification_item(row) for row in reversed(new)],cursor=newest)


@groups.post('/api/notifications/<int:notification_id>/delete')
def delete_notification(notification_id):
    """본인 알림 하나만 삭제 표시한다. 글/가입 기록/다른 수신자의 알림은 변경하지 않는다."""
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        changed=db.execute('UPDATE notifications SET deleted=1 WHERE id=? AND recipient_id=? AND deleted=0',(notification_id,session['student_id'])).rowcount
        if not changed:
            abort(404)
        # 수정 부분 3: 개별 삭제 응답도 since의 형식과 범위를 검사한다.
        data = notification_snapshot(db, request.form.get('since'))
    response=jsonify(data)
    response.headers['Cache-Control']='no-store'
    return response


@groups.post('/api/notifications/delete-all')
def delete_all_notifications():
    """확인 당시의 본인 알림 전체를 삭제한다. 그 뒤 도착한 새 알림은 보존한다."""
    # 수정 부분 3: 전체 삭제 기준 번호는 필수이며 정수 범위를 넘어갈 수 없다.
    through = notification_cursor(request.form.get('through'), required=True)
    with closing(connect()) as db,db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('UPDATE notifications SET deleted=1 WHERE recipient_id=? AND id<=? AND deleted=0',(session['student_id'],through))
        # 수정 부분 3: 전체 삭제 응답도 since의 형식과 범위를 검사한다.
        data = notification_snapshot(db, request.form.get('since'))
    response=jsonify(data)
    response.headers['Cache-Control']='no-store'
    return response


@groups.post('/notifications/<int:notification_id>/open')
def open_notification(notification_id):
    """자신의 알림만 읽음 처리한다. 삭제/종료 모임은 접근 대신 안내 후 내 모임으로 이동한다."""
    with closing(connect()) as db, db:
        row = db.execute('SELECT n.*,g.ends_at,g.deleted AS group_deleted FROM notifications n JOIN gatherings g ON g.id=n.group_id WHERE n.id=? AND n.recipient_id=? AND n.deleted=0',(notification_id,session['student_id'])).fetchone()
        if row is None:
            abort(404)
        db.execute('UPDATE notifications SET read_at=COALESCE(read_at,?) WHERE id=?',(now_key(),notification_id))
        active = not row['group_deleted'] and row['ends_at'] > now_key()
        member = db.execute('SELECT role,status FROM memberships WHERE group_id=? AND student_id=?',(row['group_id'],session['student_id'])).fetchone()
    if not active:
        flash(row['message']+(' · 이 모임은 삭제되었어요.' if row['group_deleted'] else ' · 이 모임은 활동 기간이 종료되었어요.'),'success')
        return redirect(url_for('groups.mine'))
    destination = 'groups.manage' if row['kind']=='join' and member and member['role']=='owner' and member['status']=='approved' else 'groups.board'
    return redirect(url_for(destination,group_id=row['group_id']))


@groups.post('/groups/<int:group_id>/notifications/read')
def read_group_notifications(group_id):
    """해당 계정·모임·표시 시점까지의 알림만 읽음 처리해 새 소식의 오삭제를 막는다."""
    # 수정 부분 3: 읽음 처리 기준 번호도 삭제 요청과 같은 기준으로 검사한다.
    through = notification_cursor(request.form.get('through'), required=True)
    with closing(connect()) as db, db:
        # 다른 사람의 알림과 화면을 띄운 뒤 도착한 알림은 유지한다.
        db.execute('UPDATE notifications SET read_at=? WHERE recipient_id=? AND group_id=? AND id<=? AND deleted=0 AND read_at IS NULL',(now_key(),session['student_id'],group_id,through))
    return jsonify(ok=True)


@groups.get('/groups')
def index():
    """모임 게시판의 검색 결과를 서버에서 조회하여 전체 페이지로 표시한다."""
    query,category=search_values()
    with closing(connect()) as db:
        db.execute('BEGIN')
        cards,pagination=listing(db,query=query,category=category,page=requested_page())
    return render_template('groups_index.html',cards=cards,categories=CATEGORIES,query=query,selected_category=category,pagination=pagination)


def search_values():
    """검색어 길이를 제한하고 허용 목록에 없는 카테고리는 전체로 처리한다."""
    query=request.args.get('q','').strip()[:100]
    category=request.args.get('category','')
    return query,category if category in CATEGORIES else ''


@groups.get('/api/groups/search')
def search_api():
    """메인 검색창도 동일한 SQL 검색을 사용한다. Jinja가 결과 HTML을 이스케이프한다."""
    query,category=search_values()
    with closing(connect()) as db:
        db.execute('BEGIN')
        cards,pagination=listing(db,query=query,category=category,page=requested_page())
    response=jsonify(html=render_template('group_cards.html',cards=cards,categories=CATEGORIES),count=pagination['total'],pagination=pagination,pagination_html=render_template('pagination.html',pagination=pagination,page_endpoint='main',page_args=dict(q=query,category=category)))
    response.headers['Cache-Control']='no-store'
    return response


def group_values():
    """개설·수정 공통 검증: 인원, 길이, 날짜 순서와 매주 요일이 활동 기간에 있는지 검사."""
    values = {key:request.form.get(key,'').strip() for key in ('title','category','description','location','meeting','recurrence','ends_at','weekday','meeting_time','activity_start','activity_end')}
    try:
        values['max_members'] = int(request.form.get('max_members',''))
        if not 2 <= values['max_members'] <= 100 or values['category'] not in CATEGORIES or values['recurrence'] not in ('once','weekly'):
            raise ValueError()
        if values['recurrence']=='weekly':
            weekday = int(values['weekday'])
            if not 0 <= weekday <= 6:
                raise ValueError()
            start = datetime.strptime(values['activity_start'],'%Y-%m-%d')
            end = datetime.strptime(values['activity_end'],'%Y-%m-%d').replace(hour=23,minute=59,second=59)
            time = datetime.strptime(values['meeting_time'],'%H:%M').time()
            first = start + timedelta(days=(weekday - start.weekday()) % 7)
            first = first.replace(hour=time.hour,minute=time.minute)
            if first > end or start > end:
                return values,'활동 기간 안에 선택한 요일의 모임이 한 번 이상 있어야 해요.'
            values['weekday'] = weekday
            values['meeting'] = first.isoformat(timespec='minutes')
        else:
            start = datetime.strptime(values['meeting'],'%Y-%m-%dT%H:%M')
            end = datetime.strptime(values['ends_at'],'%Y-%m-%dT%H:%M')
            if start >= end:
                return values,'활동 종료 시간은 시작 시간보다 늦어야 해요.'
            values.update(weekday=start.weekday(),meeting_time=start.strftime('%H:%M'),activity_start=start.date().isoformat(),activity_end=end.date().isoformat())
        if end <= local_now():
            return values,'활동 종료 시간은 현재보다 나중이어야 해요.'
        values['ends_at'] = end.isoformat(timespec='seconds')
        if any(not values[key] or len(values[key]) > limit for key,limit in [('title',60),('description',3000),('location',100)]):
            raise ValueError()
    except ValueError:
        return values,'제목·소개·장소·활동 일정과 최대 인원(2–100명)을 확인해 주세요.'
    return values,None


@groups.route('/groups/new',methods=['GET','POST'])
def create():
    """모임·방장 멤버십·첫 소개 글을 하나의 트랜잭션으로 만들고 게시판으로 이동한다."""
    values, error = {},None
    if request.method == 'POST':
        values,error = group_values()
        if not error:
            with closing(connect()) as db, db:
                fields = ('title','category','description','location','meeting','max_members','recurrence','ends_at','weekday','meeting_time','activity_start','activity_end')
                cursor = db.execute('INSERT INTO gatherings(title,category,description,location,meeting,max_members,recurrence,ends_at,weekday,meeting_time,activity_start,activity_end,owner_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', tuple(values[key] for key in fields)+(session['student_id'],))
                group_id = cursor.lastrowid
                db.execute("INSERT INTO memberships(group_id,student_id,name,role,status) VALUES (?,?,?,'owner','approved')",(group_id,session['student_id'],session['name']))
                db.execute('INSERT INTO board_posts(group_id,author_id,author_name,title,body) VALUES (?,?,?,?,?)',(group_id,session['student_id'],session['name'],'우리 모임을 소개해요',values['description']))
            flash('모임이 만들어졌어요. 첫 소개 글도 게시판에 올렸어요.','success')
            return redirect(url_for('groups.board',group_id=group_id))
    return render_template('group_form.html',values=values,error=error,categories=CATEGORIES)


@groups.get('/my-groups')
@groups.get('/mypage/groups')
def mine():
    """내 가입 모임, 대기/반려 신청, 탈퇴한 활동 모임의 미확인 소식을 구분한다."""
    with closing(connect()) as db:
        joined = listing(db,session['student_id'])
        pending = db.execute("SELECT g.*,m.status,m.rejection_reason FROM gatherings g JOIN memberships m ON g.id=m.group_id WHERE m.student_id=? AND m.status IN ('pending','rejected') AND g.deleted=0 AND g.ends_at>? ORDER BY g.id DESC",(session['student_id'],now_key())).fetchall()
        other_news = db.execute("SELECT DISTINCT g.id,g.title,g.ends_at FROM gatherings g JOIN notifications n ON n.group_id=g.id WHERE n.recipient_id=? AND n.deleted=0 AND n.read_at IS NULL AND g.deleted=0 AND g.ends_at>? AND NOT EXISTS (SELECT 1 FROM memberships m WHERE m.group_id=g.id AND m.student_id=? AND m.status IN ('approved','pending','rejected'))",(session['student_id'],now_key(),session['student_id'])).fetchall()
    return render_template('my_groups.html',joined=joined,pending=pending,other_news=other_news,categories=CATEGORIES)


@groups.get('/groups/<int:group_id>')
def board(group_id):
    """로그인한 학생은 게시판을 읽을 수 있다. 작성/삭제 버튼 권한은 역할별로 별도 처리한다."""
    with closing(connect()) as db:
        # 개수와 현재 페이지를 같은 읽기 트랜잭션으로 조회하여 동시 삭제 중 불일치를 줄인다.
        db.execute('BEGIN')
        group,member = group_access(db,group_id)
        total=db.execute('SELECT COUNT(*) FROM board_posts WHERE group_id=? AND deleted=0',(group_id,)).fetchone()[0]
        pagination=page_info(total,5,requested_page())
        posts = db.execute('SELECT * FROM board_posts WHERE group_id=? AND deleted=0 ORDER BY id DESC LIMIT ? OFFSET ?',(group_id,5,(pagination['page']-1)*5)).fetchall()
        images = {post['id']:post_photos(db,post['id']) for post in posts}
        count = db.execute("SELECT COUNT(*) FROM memberships WHERE group_id=? AND status='approved'",(group_id,)).fetchone()[0]
    can_manage = bool(member and member['status']=='approved' and member['role'] in ('owner','deputy'))
    return render_template('group_board.html',group=group,member=member,posts=posts,images=images,count=count,can_manage=can_manage,categories=CATEGORIES,pagination=pagination)


@groups.post('/groups/<int:group_id>/join')
def join(group_id):
    """정원과 관계없이 신청을 받되 이미 가입/대기 중이면 DB 변경·알림 생성을 생략한다."""
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        group,member = group_access(db,group_id)
        # 먼저 쓰기 잠금을 잡아 동시에 온 중복 신청도 같은 상태를 확인하게 한다.
        if member and member['status'] in ('pending','approved'):
            flash('이미 신청했거나 가입한 모임이에요.','error')
        else:
            db.execute("INSERT INTO memberships(group_id,student_id,name,status) VALUES (?,?,?,'pending') ON CONFLICT(group_id,student_id) DO UPDATE SET name=excluded.name,status='pending',role='member',rejection_reason='',requested_at=CURRENT_TIMESTAMP",(group_id,session['student_id'],session['name']))
            notify(db,group_id,[group['owner_id']],'join',f"{group['title']} · {session['name']}님이 가입을 신청했어요.")
            flash('가입 신청을 보냈어요. 모임장의 승인을 기다려 주세요.','success')
    return redirect(url_for('groups.board',group_id=group_id))


@groups.post('/groups/<int:group_id>/leave')
def leave(group_id):
    """본인 탈퇴/신청 취소. 방장은 먼저 위임해야 나갈 수 있으며 원본 기록은 보존한다."""
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        group,member = group_access(db,group_id)
        if member and member['role']=='owner':
            flash('모임장은 자신의 모임에서 탈퇴할 수 없어요.','error')
        elif member:
            db.execute("UPDATE memberships SET status='left',role='member' WHERE group_id=? AND student_id=?",(group_id,session['student_id']))
            flash('모임에서 나왔어요. 대기 중인 신청이었다면 취소됐어요.','success')
    return redirect(url_for('groups.mine'))


@groups.route('/groups/<int:group_id>/manage',methods=['GET','POST'])
def manage(group_id):
    """방장/부관리자 관리 화면. 모임 정보 수정과 신청 목록은 방장에게만 허용한다."""
    with closing(connect()) as db:
        group,member = group_access(db,group_id,('owner','deputy'))
        if request.method=='POST':
            db.execute('BEGIN IMMEDIATE')
            group_access(db,group_id,('owner',))
            values,error = group_values()
            count = db.execute("SELECT COUNT(*) FROM memberships WHERE group_id=? AND status='approved'",(group_id,)).fetchone()[0]
            if error or values['max_members'] < count:
                flash(error or '현재 멤버 수보다 정원을 줄일 수 없어요.','error')
            else:
                with db:
                    db.execute('UPDATE gatherings SET title=?,category=?,description=?,location=?,meeting=?,max_members=?,recurrence=?,ends_at=?,weekday=?,meeting_time=?,activity_start=?,activity_end=? WHERE id=?',tuple(values[key] for key in ('title','category','description','location','meeting','max_members','recurrence','ends_at','weekday','meeting_time','activity_start','activity_end'))+(group_id,))
                flash('모임 정보를 수정했어요.','success')
            return redirect(url_for('groups.manage',group_id=group_id))
        applicants = db.execute("SELECT * FROM memberships WHERE group_id=? AND status='pending' ORDER BY requested_at",(group_id,)).fetchall() if member['role']=='owner' else []
        members = db.execute("SELECT * FROM memberships WHERE group_id=? AND status='approved' ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'deputy' THEN 1 ELSE 2 END,name",(group_id,)).fetchall()
        posts = db.execute('SELECT * FROM board_posts WHERE group_id=? AND deleted=0 ORDER BY id DESC',(group_id,)).fetchall()
    return render_template('group_manage.html',group=group,member=member,applicants=applicants,members=members,posts=posts,categories=CATEGORIES,rejection_reasons=REJECTION_REASONS)


@groups.post('/groups/<int:group_id>/members/<student_id>')
def member_action(group_id,student_id):
    """방장만 승인·반려·역할 변경·위임·강제 탈퇴를 수행한다. 대상 상태를 다시 검사한다."""
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        group,_ = group_access(db,group_id,('owner',))
        target = db.execute('SELECT * FROM memberships WHERE group_id=? AND student_id=?',(group_id,student_id)).fetchone()
        if not target or target['role']=='owner': abort(400)
        action = request.form.get('action')
        if action in ('approve','reject') and target['status']=='pending':
            reason = REJECTION_REASONS.get(request.form.get('rejection_reason'))
            if action=='reject' and not reason:
                flash('거절 사유를 선택해 주세요.','error')
                return redirect(url_for('groups.manage',group_id=group_id))
            count = db.execute("SELECT COUNT(*) FROM memberships WHERE group_id=? AND status='approved'",(group_id,)).fetchone()[0]
            if action=='approve' and count >= group['max_members']:
                flash('정원이 다 찼어요. 정원을 늘린 뒤 승인해 주세요.','error')
            else:
                db.execute('UPDATE memberships SET status=?,rejection_reason=? WHERE group_id=? AND student_id=?',('approved' if action=='approve' else 'rejected',reason if action=='reject' else '',group_id,student_id))
                notify(db,group_id,[student_id],'application',f"{group['title']} · "+('가입이 승인되었어요.' if action=='approve' else f'가입 신청이 반려되었어요. 사유: {reason}'))
                flash('신청을 승인했어요.' if action=='approve' else '신청을 거절했어요.','success')
        elif action in ('deputy','member') and target['status']=='approved':
            if target['role']==action:
                abort(400)
            db.execute('UPDATE memberships SET role=? WHERE group_id=? AND student_id=?',(action,group_id,student_id))
            notify(db,group_id,[student_id],'role',f"{group['title']} · "+('부관리자로 지정되었어요.' if action=='deputy' else '부관리자 권한이 해제되었어요.'))
            flash('멤버 권한을 변경했어요.','success')
        elif action=='transfer' and target['status']=='approved':
            db.execute("UPDATE memberships SET role='member' WHERE group_id=? AND student_id=?",(group_id,session['student_id']))
            db.execute("UPDATE memberships SET role='owner' WHERE group_id=? AND student_id=?",(group_id,student_id))
            db.execute('UPDATE gatherings SET owner_id=? WHERE id=?',(student_id,group_id))
            notify(db,group_id,[student_id],'role',f"{group['title']} · 모임장으로 지정되었어요. 모임 관리 권한이 위임되었어요.")
            # 새 모임장에게 미처 처리하지 않은 신청도 알려준다.
            waiting=db.execute("SELECT COUNT(*) FROM memberships WHERE group_id=? AND status='pending'",(group_id,)).fetchone()[0]
            if waiting:
                notify(db,group_id,[student_id],'join',f"{group['title']} · 승인 대기 중인 가입 신청이 {waiting}개 있어요.")
            flash('모임장을 위임했어요. 이제 일반 멤버로 참여해요.','success')
            return redirect(url_for('groups.board',group_id=group_id))
        elif action=='remove' and target['status']=='approved':
            db.execute("UPDATE memberships SET status='removed',role='member' WHERE group_id=? AND student_id=?",(group_id,student_id))
            notify(db,group_id,[student_id],'removed',f"{group['title']} · 모임장에 의해 모임에서 탈퇴 처리되었어요.")
            flash('멤버를 탈퇴 처리했어요.','success')
        else: abort(400)
    return redirect(url_for('groups.manage',group_id=group_id))


@groups.route('/groups/<int:group_id>/posts/new',methods=['GET','POST'])
@groups.route('/groups/<int:group_id>/posts/<int:post_id>/edit',methods=['GET','POST'])
def post_editor(group_id,post_id=None):
    """방장/부관리자가 글과 사진을 작성·수정한다. 삭제는 이와 별개로 작성자 권한을 검사한다."""
    error=None
    # 작성 화면마다 새 키를 발급하되 저장 실패 시 같은 키를 유지하여 재시도할 수 있다.
    request_key=request.form.get('request_key','') if request.method=='POST' else secrets.token_urlsafe(32)
    with closing(connect()) as db:
        group,_ = group_access(db,group_id,('owner','deputy'))
        post = db.execute('SELECT * FROM board_posts WHERE id=? AND group_id=? AND deleted=0',(post_id,group_id)).fetchone() if post_id else None
        if post_id and post is None: abort(404)
        values=dict(post) if post else {}
        images = post_photos(db,post_id) if post_id else []
        if request.method=='POST':
            if not post_id and (not 32 <= len(request_key) <= 64 or any(char not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for char in request_key)):
                abort(400,description='글쓰기 화면을 다시 열고 제출해 주세요.')
            values={'title':request.form.get('title','').strip(),'body':request.form.get('body','').strip()}
            if not values['title'] or len(values['title'])>100 or not values['body'] or len(values['body'])>10000:
                error='제목(100자 이내)과 내용(10,000자 이내)을 입력해 주세요.'
            else:
                try:
                    removed = {int(value) for value in request.form.getlist('remove_images')}
                    if not removed.issubset({image['id'] for image in images}):
                        abort(400)
                    uploads = [file for file in request.files.getlist('images') if file.filename]
                    if len(images)-len(removed)+len(uploads)>MAX_IMAGES:
                        raise ValueError('글 하나에 사진은 최대 5장까지 올릴 수 있어요.')
                    # 모든 사진의 검증을 끝내고 나서만 파일/DB를 저장한다.
                    processed = [prepare_photo(file) for file in uploads]
                    created_files = []
                    try:
                        with db:
                            db.execute('BEGIN IMMEDIATE')
                            group_access(db,group_id,('owner','deputy'))
                            if not post_id and db.execute('SELECT id FROM board_posts WHERE group_id=? AND author_id=? AND request_key=?',(group_id,session['student_id'],request_key)).fetchone():
                                # 같은 폼의 재전송에는 글/사진/알림을 다시 만들지 않는다.
                                flash('이미 저장된 게시글이에요.','success')
                                return redirect(url_for('groups.board',group_id=group_id))
                            if post_id:
                                db.execute('UPDATE board_posts SET title=?,body=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(values['title'],values['body'],post_id))
                                saved_id = post_id
                            else:
                                saved_id = db.execute('INSERT INTO board_posts(group_id,author_id,author_name,title,body,request_key) VALUES (?,?,?,?,?,?)',(group_id,session['student_id'],session['name'],values['title'],values['body'],request_key)).lastrowid
                                # 수정에는 새 글 알림을 보내지 않는다. 새 글은 승인 멤버에게만 알린다.
                                recipients=[row['student_id'] for row in db.execute("SELECT student_id FROM memberships WHERE group_id=? AND status='approved'",(group_id,))]
                                notify(db,group_id,recipients,'post',f"{group['title']} · {session['name']}님이 새 글 ‘{values['title']}’을 올렸어요.")
                            folder = Path(current_app.instance_path)/'uploads'
                            if processed:
                                folder.mkdir(exist_ok=True)
                            for filename, content in processed:
                                target = folder/filename
                                with target.open('xb') as destination:
                                    created_files.append(target)
                                    destination.write(content)
                                db.execute('INSERT INTO post_images(post_id,filename) VALUES (?,?)',(saved_id,filename))
                            for image_id in removed:
                                db.execute('UPDATE post_images SET deleted=1 WHERE id=? AND post_id=?',(image_id,saved_id))
                    except Exception:
                        # 현재 요청이 만든 파일만 정리한다. 기존 사진은 보존한다.
                        for target in created_files:
                            target.unlink(missing_ok=True)
                        raise
                    flash('게시글과 사진을 저장했어요.','success')
                    return redirect(url_for('groups.board',group_id=group_id))
                except ValueError as failure:
                    error = str(failure) or '사진 선택을 확인해 주세요.'
                except (OSError, sqlite3.Error):
                    error = '사진을 저장하지 못했어요. 잠시 후 다시 시도해 주세요.'
    return render_template('post_form.html',group=group,values=values,error=error,post_id=post_id,images=images,request_key=request_key)


def post_photos(db,post_id):
    """제외되지 않은 사진만 가져온다. 사진은 DB가 아닌 서버 폴더에 저장되어 있다."""
    return db.execute('SELECT id,filename FROM post_images WHERE post_id=? AND deleted=0 ORDER BY id',(post_id,)).fetchall()


def prepare_photo(upload):
    """확장자·실제 파일 형식·용량·픽셀 수를 검증한 뒤 안전하게 재인코딩한다."""
    extension=Path(upload.filename or '').suffix.lower()
    if extension not in IMAGE_FORMATS:
        raise ValueError('사진 확장자는 JPG·JPEG·PNG·WEBP만 허용해요.')
    # 5MB+1만 읽어 초과 여부를 판단하므로 큰 파일 전체를 메모리에 읽지 않는다.
    raw = upload.stream.read(MAX_IMAGE_BYTES+1)
    if len(raw)>MAX_IMAGE_BYTES:
        raise ValueError('사진은 장당 5MB 이하로 올려주세요.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as image:
                if image.format != IMAGE_FORMATS[extension]:
                    raise ValueError('확장자와 실제 사진 형식이 달라요. 올바른 확장자로 다시 올려주세요.')
                if image.width*image.height>20_000_000:
                    raise ValueError('JPG·PNG·WEBP 사진을 선택해 주세요. 사진은 2,000만 픽셀 이하여야 해요.')
                image.verify()
            with Image.open(BytesIO(raw)) as original:
                image = ImageOps.exif_transpose(original)
                image.thumbnail((2400,2400))
                transparent = image.mode in ('RGBA','LA') or 'transparency' in image.info
                image = image.convert('RGBA' if transparent else 'RGB')
                # 재인코딩하여 원래 파일 이름과 위치 정보(EXIF) 등 메타데이터를 제거한다.
                image.info.clear()
                output = BytesIO()
                image.save(output,format='PNG' if transparent else 'JPEG',quality=88)
                filename=secrets.token_hex(20)+('.png' if transparent else '.jpg')
                return filename,output.getvalue()
    except (UnidentifiedImageError,OSError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise ValueError('읽을 수 없는 사진이에요. JPG·PNG·WEBP 파일로 다시 선택해 주세요.') from None


@groups.get('/groups/<int:group_id>/posts/<int:post_id>/images/<int:image_id>')
def post_image(group_id,post_id,image_id):
    """사진 URL도 모임/게시글/사진 상태를 확인한다. static 공개 경로로 제공하지 않는다."""
    with closing(connect()) as db:
        group_access(db,group_id)
        image = db.execute('SELECT i.filename FROM post_images i JOIN board_posts p ON p.id=i.post_id WHERE i.id=? AND p.id=? AND p.group_id=? AND i.deleted=0 AND p.deleted=0',(image_id,post_id,group_id)).fetchone()
        if not image:
            abort(404)
    response = send_from_directory(Path(current_app.instance_path)/'uploads',image['filename'],max_age=0)
    response.headers['Cache-Control']='private, no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    return response


@groups.post('/groups/<int:group_id>/posts/<int:post_id>/delete')
def delete_post(group_id,post_id):
    """방장은 모든 글, 부관리자는 본인 글만 삭제한다. 소속 모임까지 검사하여 우회를 막는다."""
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        _,member=group_access(db,group_id,('owner','deputy'))
        post=db.execute('SELECT * FROM board_posts WHERE id=? AND group_id=? AND deleted=0',(post_id,group_id)).fetchone()
        if post is None:
            abort(404)
        if member['role']=='deputy' and post['author_id']!=session['student_id']:
            abort(403, description='부관리자는 본인이 작성한 글만 삭제할 수 있어요.')
        db.execute('UPDATE board_posts SET deleted=1 WHERE id=? AND group_id=?',(post_id,group_id))
    flash('게시글을 삭제했어요.','success')
    return redirect(url_for('groups.manage',group_id=group_id))


@groups.post('/groups/<int:group_id>/delete')
def delete_group(group_id):
    """방장만 모임을 삭제한다. 원본은 복구 가능하게 보존하되 접근은 차단한다."""
    with closing(connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        group,_=group_access(db,group_id,('owner',))
        recipients=[row['student_id'] for row in db.execute("SELECT student_id FROM memberships WHERE group_id=? AND status IN ('approved','pending')",(group_id,))]
        notify(db,group_id,recipients,'deleted',f"{group['title']} · 모임장에 의해 모임이 삭제되었어요.")
        db.execute('UPDATE gatherings SET deleted=1 WHERE id=?',(group_id,))
    flash('모임을 삭제했어요. 게시판과 목록에서 더 이상 표시되지 않아요.','success')
    return redirect(url_for('groups.mine'))
