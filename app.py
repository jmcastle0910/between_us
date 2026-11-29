"""앱 진입점: 테스트 로그인, 관심 카테고리, 시간표와 개인 화면.

모임·게시글·가입·알림은 groups.py에 분리한다. 학교 인증/시간표 API는 연동하지 않는다.
"""

import hmac
import os
import secrets
import json
import sqlite3
from pathlib import Path
from datetime import timedelta
from contextlib import contextmanager

from flask import Flask, redirect, render_template, request, session, url_for, jsonify
# 수정 부분 2: 로그인·설정 저장·로그아웃에 같은 CSRF 검증을 적용한다.
from input_validation import csrf_matches
from groups import groups, main_groups, personal_summary, search_values, requested_page

app = Flask(__name__)
app.register_blueprint(groups)
# 서명된 세션 쿠키를 사용한다. 키를 고정하지 않으면 서버 재시작 때 기존 로그인은 풀린다.
# HttpOnly는 JS의 쿠키 읽기를, SameSite는 일부 교차 사이트 요청을 제한한다.
app.config.update(
    # 디버그를 켜지 않아도 화면 파일 변경은 다시 읽는다. 파이썬 기능 변경은 서버 재시작 필요.
    TEMPLATES_AUTO_RELOAD=True,
    SECRET_KEY=os.environ.get("BETWEEN_US_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    MAX_CONTENT_LENGTH=30 * 1024 * 1024,
)


@app.errorhandler(413)
def upload_too_large(error):
    """전체 업로드 요청이 30MB를 넘으면 오류 화면을 보여준다(사진별 제한은 별도)."""
    return render_template('upload_error.html'), 413

CATEGORIES = {'meal': '밥 · 카페', 'study': '공부', 'book': '독서', 'game': '게임', 'exercise': '운동', 'walk': '산책', 'culture': '문화 · 취미', 'chat': '가벼운 대화'}
TEST_USERS = {'1111':'김철수', '2222':'이영희', '3333':'박민수'}
# 개발/발표 전용 계정이다. 실제 운영에서는 공식 인증으로 교체해야 한다.


def read_preferences():
    """로그인 사용자의 관심 카테고리를 JSON에서 목록으로 복원한다."""
    with schedule_db() as db:
        row = db.execute('SELECT categories FROM preferences WHERE student_id=?', (session['student_id'],)).fetchone()
    return json.loads(row[0]) if row else []


@app.route("/", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    """첫 진입 시 로그인 화면을 표시한다. 학교 인증 연동 전 테스트 계정 사용."""
    if session.get("student_id"):
        return redirect(url_for("welcome"))
    session.setdefault("csrf_token", secrets.token_urlsafe(32))
    error = None
    student_id = ""
    remember = False
    if request.method == "POST":
        student_id = request.form.get("student_id", "").strip()
        password = request.form.get("password", "")
        remember = request.form.get("remember") == "on"
        supplied_token = request.form.get("csrf_token", "")
        # 남의 사이트에서 임의로 제출한 로그인 폼을 거부한다. 비밀번호는 저장하지 않는다.
        # 수정 부분 2: 잘못된 문자 형식의 토큰도 로그인 실패 안내로 처리한다.
        if not csrf_matches(supplied_token, session["csrf_token"]):
            error = "화면을 새로고침한 뒤 다시 로그인해 주세요."
        elif student_id not in TEST_USERS or password != "test":
            error = "학번 또는 비밀번호를 확인해 주세요."
        else:
            # 3333는 반복 시연용 계정: 저장된 데이터와 무관하게 매 로그인마다 안내 재생.
            preview_first_login = student_id == '3333' or session.get('preview_first_login', False)
            # 로그인 성공 시 이전 세션을 지우고 CSRF 토큰도 새로 발급한다.
            session.clear()
            session.permanent = remember
            session.update(student_id=student_id, name=TEST_USERS[student_id], csrf_token=secrets.token_urlsafe(32))
            return redirect(url_for("welcome", preview='1') if preview_first_login else url_for("welcome"))
    return render_template("login.html", error=error, student_id=student_id, remember=remember)


@app.get('/demo/first-login')
def first_login_demo():
    """테스트용 시작 링크. 세션만 초기화하고 저장된 사용자 데이터는 보존한다."""
    session.clear()
    session['preview_first_login'] = True
    return redirect(url_for('login'))


def read_schedule():
    """미등록은 None, 빈 시간표 등록은 []로 구별하여 초기 안내 여부를 판단한다."""
    with schedule_db() as db:
        row = db.execute("SELECT entries FROM timetables WHERE student_id=?", (session['student_id'],)).fetchone()
    return json.loads(row[0]) if row else None


@contextmanager
def schedule_db():
    """시간표·관심 데이터용 연결. 성공 시 커밋, 예외 시 롤백하고 항상 닫는다."""
    Path(app.instance_path).mkdir(exist_ok=True)
    db = sqlite3.connect(Path(app.instance_path) / 'between_us.sqlite3')
    db.execute('CREATE TABLE IF NOT EXISTS timetables (student_id TEXT PRIMARY KEY, entries TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS preferences (student_id TEXT PRIMARY KEY, categories TEXT NOT NULL)')
    try:
        with db:
            yield db
    finally:
        db.close()


@app.get("/welcome")
def welcome():
    """설정 완료 사용자는 메인으로, 신규/반복 시연 사용자는 첫 안내로 보낸다."""
    if not session.get("student_id"):
        return redirect(url_for("login"))
    if read_schedule() is not None and read_preferences() and request.args.get('preview') != '1':
        return redirect(url_for('main'))
    return render_template("onboarding.html", editing=False, categories=CATEGORIES, preferences=read_preferences())


@app.get('/timetable')
def timetable():
    """첫 안내와 같은 화면을 시간표 편집 모드로 재사용한다."""
    if not session.get('student_id'):
        return redirect(url_for('login'))
    return render_template('onboarding.html', editing=True, categories=CATEGORIES, preferences=read_preferences())


@app.get('/mypage')
def mypage():
    """현재 계정의 모임 수·시간표·관심 설정을 한 화면에 모은다."""
    if not session.get('student_id'):
        return redirect(url_for('login'))
    return render_template('mypage.html',summary=personal_summary(),entries=read_schedule(),preferences=read_preferences(),categories=CATEGORIES)


@app.get('/preferences')
def preferences():
    """관심 카테고리만 변경하는 모드. 저장 후에는 마이페이지로 돌아간다."""
    if not session.get('student_id'):
        return redirect(url_for('login'))
    return render_template('onboarding.html', editing=False, preferences_only=True, categories=CATEGORIES, preferences=read_preferences())


@app.post('/api/preferences')
def preferences_api():
    """JSON 저장 요청은 로그인·CSRF·입력 자료형·허용 카테고리를 서버에서 검사한다."""
    if not session.get('student_id'):
        return jsonify(error='로그인이 필요해요.'), 401
    # 수정 부분 2: 관심 카테고리 저장 요청의 CSRF 토큰을 공통 검사한다.
    if not csrf_matches(request.headers.get('X-CSRF-Token', ''), session.get('csrf_token', '!')):
        return jsonify(error='새로고침 후 다시 시도해 주세요.'), 400
    data = request.get_json(silent=True)
    selected = data.get('categories') if isinstance(data, dict) else None
    if not isinstance(selected, list) or not 1 <= len(selected) <= len(CATEGORIES) or any(not isinstance(item, str) or item not in CATEGORIES for item in selected):
        return jsonify(error='관심 있는 카테고리를 하나 이상 선택해 주세요.'), 400
    selected = list(dict.fromkeys(selected))
    # 같은 카테고리를 여러 번 보내도 한 번만 저장한다. SQL 값은 ?에 바인딩한다.
    with schedule_db() as db:
        db.execute('INSERT OR REPLACE INTO preferences VALUES (?,?)', (session['student_id'], json.dumps(selected)))
    return jsonify(ok=True)


@app.get('/main')
def main():
    """설정 완료 뒤 실제 모임 목록과 가입 모임의 최신 글을 보여준다(자동 추천 아님)."""
    if not session.get('student_id'):
        return redirect(url_for('login'))
    entries = read_schedule()
    if entries is None or not read_preferences():
        return redirect(url_for('welcome'))
    query,category=search_values()
    joined,gatherings,pagination=main_groups(query,category,requested_page())
    return render_template('main_dashboard.html',entries=entries,preferences=read_preferences(),categories=CATEGORIES,joined=joined,gatherings=gatherings,pagination=pagination,query=query,selected_category=category)


@app.route('/api/timetable', methods=['GET', 'POST'])
def schedule_api():
    """GET은 저장/예시 시간표, POST는 검증한 시간표 저장. 사용자별로 분리한다."""
    if not session.get('student_id'):
        return jsonify(error='로그인이 필요해요.'), 401
    if request.method == 'GET':
        entries = read_schedule()
        # 학교 API 연동 전, 명시적으로 표시하는 테스트 시간표.
        demo = [dict(id='demo1', title='웹 프로그래밍', day=0, start='09:00', end='11:00', place='예시 강의실'), dict(id='demo2', title='데이터베이스', day=1, start='10:00', end='12:00', place='예시 강의실'), dict(id='demo3', title='교양 수업', day=2, start='13:00', end='15:00', place='예시 강의실'), dict(id='demo4', title='팀 프로젝트', day=3, start='09:00', end='11:00', place='예시 강의실')]
        return jsonify(entries=entries if entries is not None else demo, source='saved' if entries is not None else 'demo')
    # 수정 부분 2: 시간표 저장 요청의 CSRF 토큰을 공통 검사한다.
    if not csrf_matches(request.headers.get('X-CSRF-Token', ''), session.get('csrf_token', '!')):
        return jsonify(error='새로고침 후 다시 시도해 주세요.'), 400
    data = request.get_json(silent=True)
    entries = data.get('entries') if isinstance(data, dict) else None
    if not isinstance(entries, list) or len(entries) > 50:
        return jsonify(error='일정은 최대 50개까지 등록할 수 있어요.'), 400
    clean = []
    # 화면 검증만 믿지 않는다. 직접 HTTP 요청을 보내도 일정 수·시간·겹침을 검증한다.
    try:
        for entry in entries:
            title, place = entry['title'].strip(), entry.get('place', '').strip()
            day, start, end = entry['day'], entry['start'], entry['end']
            def valid_time(value):
                """08:00~20:00의 정규 HH:MM 표기 및 30분 단위만 허용한다."""
                hour, minute = map(int, value.split(':'))
                return len(value) == 5 and value == f'{hour:02}:{minute:02}' and 8 <= hour <= 20 and minute in (0, 30) and (hour != 20 or minute == 0)
            if not title or len(title) > 40 or len(place) > 60 or type(day) is not int or not 0 <= day <= 4 or not valid_time(start) or not valid_time(end) or start >= end:
                raise ValueError()
            if any(item['day'] == day and start < item['end'] and end > item['start'] for item in clean):
                return jsonify(error='같은 요일에 겹치는 일정이 있어요.'), 400
            clean.append(dict(id=secrets.token_hex(6), title=title, place=place, day=day, start=start, end=end))
        # 모든 일정을 먼저 검증한 후 저장하여 중간 오류로 일부만 저장되는 것을 막는다.
    except (ValueError, KeyError, TypeError, AttributeError):
        return jsonify(error='일정 이름과 시간(08:00–20:00)을 확인해 주세요.'), 400
    with schedule_db() as db:
        db.execute('INSERT OR REPLACE INTO timetables VALUES (?,?)', (session['student_id'], json.dumps(clean, ensure_ascii=False)))
    return jsonify(ok=True)


@app.post("/logout")
def logout():
    """CSRF 확인 후 로그인 세션만 제거한다. 시간표·모임 데이터는 지우지 않는다."""
    # 수정 부분 2: 로그아웃 요청에도 동일한 토큰 검증을 적용한다.
    if not csrf_matches(request.form.get("csrf_token", ""), session.get("csrf_token", "!")):
        return "잘못된 요청입니다.", 400
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    # 기본은 이 컴퓨터에서만 접속. 휴대폰 확인 시에만 호스트를 별도로 지정한다.
    app.run(host=os.environ.get("BETWEEN_US_HOST", "127.0.0.1"), port=int(os.environ.get("BETWEEN_US_PORT", "5002")), debug=False)
