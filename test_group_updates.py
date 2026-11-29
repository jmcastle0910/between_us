"""사진, 반복 일정, 활동 종료, 정원 초과 신청, 거절 사유 검사."""
import sqlite3
from contextlib import closing
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
import unittest

from PIL import Image
from app import app
from groups import connect, local_now, listing, meeting_label
import test_groups as baseline


def photo(color='orange',format='PNG'):
    output=BytesIO()
    Image.new('RGB',(40,30),color).save(output,format=format)
    output.seek(0)
    return output


class GroupUpdatesTest(baseline.GroupFlowTest):
    def test_weekly_schedule_and_validation(self):
        start=self.start.date();end=start+timedelta(days=21)
        data=dict(title='매주 독서',category='book',description='독서 모임',location='도서관',max_members='4',recurrence='weekly',weekday='2',meeting_time='14:30',activity_start=start.isoformat(),activity_end=end.isoformat())
        response=self.post(self.owner,'/groups/new',**data)
        self.assertEqual(response.status_code,302)
        group_id=int(response.location.rsplit('/',1)[1])
        with app.app_context(),closing(connect()) as db:
            group=db.execute('SELECT * FROM gatherings WHERE id=?',(group_id,)).fetchone()
            self.assertEqual(group['weekday'],2)
            self.assertEqual(group['activity_end'],end.isoformat())
            self.assertIn('매주 수요일 14:30',meeting_label(group))
        self.assertIn('매주 수요일 14:30'.encode(),self.owner.get(response.location).data)
        for change in ({'weekday':'7'},{'activity_end':(start-timedelta(days=1)).isoformat()},{'meeting_time':'bad'}):
            invalid=data|change
            self.assertEqual(self.post(self.owner,'/groups/new',**invalid).status_code,200)

    def test_full_group_can_apply_and_reason_is_visible(self):
        self.post(self.deputy,self.board+'/join')
        self.post(self.owner,self.board+'/members/2222',action='approve')
        self.assertIn('지금은 정원이 찼지만 신청할 수 있어요'.encode(),self.other.get(self.board).data)
        self.post(self.other,self.board+'/join')
        self.post(self.owner,self.board+'/members/3333',action='approve')
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute("SELECT status FROM memberships WHERE student_id='3333'").fetchone()[0],'pending')
        self.post(self.owner,self.board+'/members/3333',action='reject')
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute("SELECT status FROM memberships WHERE student_id='3333'").fetchone()[0],'pending')
        self.post(self.owner,self.board+'/members/3333',action='reject',rejection_reason='stopping')
        self.assertIn('모임 활동 중지 예정이에요'.encode(),self.other.get('/my-groups').data)
        self.assertIn('모임 활동 중지 예정이에요'.encode(),self.other.get(self.board).data)
        self.post(self.other,self.board+'/join')
        data=dict(title='정원 확대',category='study',description='함께 공부',location='도서관',meeting=self.start.isoformat(timespec='minutes'),ends_at=(self.start+timedelta(hours=2)).isoformat(timespec='minutes'),max_members='3',recurrence='once')
        self.post(self.owner,self.manage,**data)
        self.post(self.owner,self.board+'/members/3333',action='approve')
        with app.app_context(),closing(connect()) as db:
            row=db.execute("SELECT status,rejection_reason FROM memberships WHERE student_id='3333'").fetchone()
            self.assertEqual(tuple(row),('approved',''))

    def test_upload_and_edit_remove_security(self):
        response=self.post(self.owner,self.board+'/posts/new',title='사진 공지',body='사진입니다',images=[(photo(),'../../test.png'),(photo('green'),'green.png')])
        self.assertEqual(response.status_code,302)
        with app.app_context(),closing(connect()) as db:
            post_id=db.execute("SELECT id FROM board_posts WHERE title='사진 공지'").fetchone()[0]
            images=db.execute('SELECT * FROM post_images WHERE post_id=?',(post_id,)).fetchall()
            self.assertEqual(len(images),2)
            self.assertNotIn('test',images[0]['filename'])
        url=f'{self.board}/posts/{post_id}/images/{images[0]["id"]}'
        with self.other.get(url) as response:
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
        self.assertEqual(app.test_client().get(url).status_code,302)
        response=self.post(self.owner,self.board+f'/posts/{post_id}/edit',title='사진 수정',body='본문',remove_images=str(images[0]['id']))
        self.assertEqual(response.status_code,302)
        self.assertEqual(self.owner.get(url).status_code,404)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM post_images WHERE post_id=? AND deleted=0',(post_id,)).fetchone()[0],1)
        # 확장자만 사진인 스크립트, 손상된 파일, 과다 사진 및 과대 파일을 차단한다.
        for files in ([(BytesIO(b'<script>alert(1)</script>'),'evil.png')],[(photo(),'test.png') for _ in range(6)],[(BytesIO(b'x'*(5*1024*1024+1)),'huge.png')]):
            result=self.post(self.owner,self.board+'/posts/new',title='잘못된 사진',body='본문',images=files)
            self.assertEqual(result.status_code,200)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM board_posts WHERE title='잘못된 사진'").fetchone()[0],0)
        self.assertEqual(self.post(self.other,self.board+'/posts/new',title='권한 없음',body='본문',images=(photo(),'test.png')).status_code,403)

    def test_expiry_removes_all_surfaces_without_erasing_data(self):
        self.post(self.owner,self.board+'/posts/new',title='사진 공지',body='본문',images=(photo(),'test.png'))
        self.post(self.other,self.board+'/join')
        with app.app_context(),closing(connect()) as db:
            image=db.execute('SELECT * FROM post_images LIMIT 1').fetchone()
        future=self.start+timedelta(hours=3)
        with patch('groups.local_now',return_value=future):
            for path in (self.board,self.manage,self.board+'/posts/new',self.board+f'/posts/{image["post_id"]}/images/{image["id"]}'):
                self.assertEqual(self.owner.get(path).status_code,404)
            self.assertEqual(self.post(self.other,self.board+'/join').status_code,404)
            self.assertNotIn('검증 모임'.encode(),self.owner.get('/main').data)
            self.assertNotIn('검증 모임'.encode(),self.owner.get('/my-groups').data)
            self.assertNotIn('검증 모임'.encode(),self.other.get('/my-groups').data)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM gatherings').fetchone()[0],1)
            self.assertTrue((Path(app.instance_path)/'uploads'/image['filename']).is_file())

    def test_existing_schema_migration(self):
        # 종료 기간이 없던 기존 모임은 지우지 않고 종료 정보를 보완한다.
        with app.app_context(),closing(connect()) as db,db:
            db.execute('UPDATE gatherings SET ends_at=NULL WHERE id=?',(self.group_id,))
        with app.app_context(),closing(connect()) as db:
            group=db.execute('SELECT * FROM gatherings WHERE id=?',(self.group_id,)).fetchone()
            self.assertTrue(group['ends_at'].endswith('23:59:59'))
            self.assertEqual(group['title'],'검증 모임')

    def test_legacy_schema_adds_columns(self):
        import tempfile
        previous=app.instance_path
        with tempfile.TemporaryDirectory() as folder:
            app.instance_path=folder
            try:
                with closing(sqlite3.connect(Path(folder)/'between_us.sqlite3')) as old,old:
                    old.executescript('''CREATE TABLE gatherings (id INTEGER PRIMARY KEY,title TEXT NOT NULL,category TEXT NOT NULL,description TEXT NOT NULL,location TEXT NOT NULL,meeting TEXT NOT NULL,max_members INTEGER NOT NULL,owner_id TEXT NOT NULL,recurrence TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
                    CREATE TABLE memberships (group_id INTEGER,student_id TEXT,name TEXT,role TEXT,status TEXT,requested_at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(group_id,student_id));''')
                    old.execute("INSERT INTO gatherings VALUES (1,'이전 모임','study','소개','도서관',?,4,'1111','weekly',CURRENT_TIMESTAMP)",(self.start.isoformat(timespec='minutes'),))
                with app.app_context(),closing(connect()) as db:
                    row=db.execute('SELECT * FROM gatherings').fetchone()
                    self.assertEqual(row['title'],'이전 모임')
                    self.assertEqual(row['weekday'],self.start.weekday())
                    self.assertEqual(row['activity_end'],(self.start+timedelta(days=90)).date().isoformat())
                    self.assertIn('rejection_reason',[column['name'] for column in db.execute('PRAGMA table_info(memberships)')])
            finally:app.instance_path=previous


if __name__=='__main__':unittest.main()
