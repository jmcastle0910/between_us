"""과제 체크리스트: 확장자·용량, 안전한 SQL 검색, 알림 중복·수신 대상.

모든 데이터와 업로드는 임시 instance에 저장한다. 실제 사용자 DB를 수정하지 않는다.
"""
from contextlib import closing
from datetime import timedelta
from io import BytesIO
from pathlib import Path
import unicodedata
import test_groups as baseline
from PIL import Image
from app import app
from groups import connect


def image_bytes(format='PNG'):
    """작은 실제 이미지를 만들고 파일 포인터를 처음으로 되돌린다."""
    stream=BytesIO()
    Image.new('RGB',(8,8),'green').save(stream,format=format)
    stream.seek(0)
    return stream


class RequirementsTest(baseline.GroupFlowTest):
    def notifications(self,client):
        return client.get('/api/notifications').get_json()

    def enroll(self):
        self.post(self.deputy,self.board+'/join')
        self.post(self.owner,self.board+'/members/2222',action='approve')

    def test_unsupported_extensions_are_rejected_even_for_real_png(self):
        """기존 누락: 정상 PNG라도 .txt면 거부하고 DB/파일에 남기지 않는다."""
        for filename in ('image.txt','image.exe','image','image.png.txt','image.svg'):
            with self.subTest(filename=filename):
                response=self.post(self.owner,self.board+'/posts/new',title='거부 대상',body='본문',images=(image_bytes(),filename))
                self.assertEqual(response.status_code,200)
                self.assertIn('사진 확장자는'.encode(),response.data)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM board_posts WHERE title='거부 대상'").fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM post_images').fetchone()[0],0)
        self.assertFalse((Path(app.instance_path)/'uploads').exists())

    def test_allowed_extensions_and_actual_image_format(self):
        """허용 대소문자 확장자는 저장하고 다른 실제 형식/위장 스크립트는 거부한다."""
        for filename,format in [('image.JPG','JPEG'),('image.jpeg','JPEG'),('image.PNG','PNG'),('image.webp','WEBP')]:
            with self.subTest(filename=filename):
                self.assertEqual(self.post(self.owner,self.board+'/posts/new',title='정상 사진',body='본문',images=(image_bytes(format),filename)).status_code,302)
        for payload,filename in [(image_bytes('PNG'),'fake.jpg'),(BytesIO(b'<script>alert(1)</script>'),'fake.png')]:
            self.assertEqual(self.post(self.owner,self.board+'/posts/new',title='위장 사진',body='본문',images=(payload,filename)).status_code,200)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM board_posts WHERE title='위장 사진'").fetchone()[0],0)

    def test_file_size_and_multi_upload_all_or_nothing(self):
        """5MB 초과와 정상+비허용 확장자 혼합 요청은 글과 사진을 모두 저장하지 않는다."""
        self.assertEqual(self.post(self.owner,self.board+'/posts/new',title='용량 거부',body='본문',images=(BytesIO(b'x'*(5*1024*1024+1)),'large.png')).status_code,200)
        self.assertEqual(self.post(self.owner,self.board+'/posts/new',title='혼합 거부',body='본문',images=[(image_bytes(),'ok.png'),(image_bytes(),'bad.txt')]).status_code,200)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM board_posts').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM post_images').fetchone()[0],0)

    def test_sql_search_literals_categories_and_injection(self):
        """LIKE 와일드카드도 글자 그대로 찾으며 따옴표가 SQL 명령으로 실행되지 않는다."""
        title="100% 할인_스터디 O'Reilly \\ Café"
        with app.app_context(),closing(connect()) as db,db:
            db.execute('UPDATE gatherings SET title=? WHERE id=?',(title,self.group_id))
        self.post(self.owner,'/groups/new',title='다른 독서 모임',category='book',description='책을 읽어요',location='학생회관',meeting=self.start.isoformat(timespec='minutes'),ends_at=(self.start+timedelta(hours=2)).isoformat(timespec='minutes'),max_members=4,recurrence='once')
        for query in ('%','_','\\',"O'Reilly",'CAFÉ',unicodedata.normalize('NFD','Café'),'도서관','함께 공부'):
            with self.subTest(query=query):
                data=self.other.get('/api/groups/search',query_string={'q':query}).get_json()
                self.assertEqual(data['count'],1)
        for query in ("' OR 1=1 --",'" OR "1"="1',"'; DROP TABLE gatherings; --",'없는모임'):
            self.assertEqual(self.owner.get('/api/groups/search',query_string={'q':query}).get_json()['count'],0)
            self.assertEqual(self.owner.get('/groups',query_string={'q':query}).status_code,200)
        for query,category,count in [('','',2),('','book',1),('%','book',0),('   ','invalid',2)]:
            self.assertEqual(self.owner.get('/api/groups/search',query_string={'q':query,'category':category}).get_json()['count'],count)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM gatherings').fetchone()[0],2)

    def test_search_escape_and_lifecycle(self):
        """결과 HTML의 스크립트 이스케이프, 로그인 필요, 삭제/종료 제외를 확인한다."""
        with app.app_context(),closing(connect()) as db,db:
            db.execute('UPDATE gatherings SET title=? WHERE id=?',('<script>alert(1)</script>',self.group_id))
        data=self.other.get('/api/groups/search').get_json()
        self.assertNotIn('<script>alert(1)</script>',data['html'])
        self.assertIn('&lt;script&gt;',data['html'])
        self.assertEqual(app.test_client().get('/api/groups/search').status_code,302)
        with app.app_context(),closing(connect()) as db,db:
            db.execute('UPDATE gatherings SET deleted=1 WHERE id=?',(self.group_id,))
        self.assertEqual(self.other.get('/api/groups/search').get_json()['count'],0)
        with app.app_context(),closing(connect()) as db,db:
            db.execute("UPDATE gatherings SET deleted=0,ends_at='2000-01-01T00:00:00' WHERE id=?",(self.group_id,))
        self.assertEqual(self.other.get('/api/groups/search').get_json()['count'],0)

    def test_duplicate_join_approve_and_role_notifications(self):
        """같은 신청·승인·부관리자 지정 재요청은 해당 알림을 늘리지 않는다."""
        for _ in range(3):
            self.post(self.deputy,self.board+'/join')
        self.assertEqual(len(self.notifications(self.owner)['items']),1)
        self.assertEqual(self.notifications(self.deputy)['items'],[])
        self.assertEqual(self.notifications(self.other)['items'],[])
        self.post(self.owner,self.board+'/members/2222',action='approve')
        self.assertEqual(self.post(self.owner,self.board+'/members/2222',action='approve').status_code,400)
        self.assertEqual(len(self.notifications(self.deputy)['items']),1)
        self.post(self.owner,self.board+'/members/2222',action='deputy')
        self.assertEqual(self.post(self.owner,self.board+'/members/2222',action='deputy').status_code,400)
        self.assertEqual(len(self.notifications(self.deputy)['items']),2)

    def test_new_post_retry_one_post_one_notification(self):
        """동일 폼 제출 키를 반복해도 글/사진/알림은 1회만 생성된다."""
        self.enroll()
        before=len(self.notifications(self.deputy)['items'])
        key='same-form-'+'a'*32
        for _ in range(3):
            self.assertEqual(self.post(self.owner,self.board+'/posts/new',title='중복 방지 글',body='본문',request_key=key,images=(image_bytes(),'photo.png')).status_code,302)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM board_posts WHERE title='중복 방지 글'").fetchone()[0],1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM post_images').fetchone()[0],1)
        self.assertEqual(len(list((Path(app.instance_path)/'uploads').iterdir())),1)
        self.assertEqual(len(self.notifications(self.deputy)['items']),before+1)
        self.assertFalse(any(item['message'].endswith('을 올렸어요.') for item in self.notifications(self.owner)['items']))
        self.assertEqual(self.notifications(self.other)['items'],[])
        # 다른 폼으로 같은 제목을 쓰는 것은 별개의 새 글이므로 정상 허용한다.
        self.post(self.owner,self.board+'/posts/new',title='중복 방지 글',body='본문')
        self.assertEqual(len(self.notifications(self.deputy)['items']),before+2)

    def test_readonly_refresh_does_not_create_notifications(self):
        """알림 폴링/페이지 새로고침과 읽음 처리 재요청은 새 알림을 만들지 않는다."""
        self.enroll()
        original=self.notifications(self.deputy)['items']
        for _ in range(3):
            self.deputy.get('/mypage')
            self.deputy.get(self.board)
            self.assertEqual([item['id'] for item in self.notifications(self.deputy)['items']],[item['id'] for item in original])
        cursor=max(item['id'] for item in original)
        for _ in range(2):
            self.post(self.deputy,self.board+'/notifications/read',through=cursor)
        self.assertEqual(self.notifications(self.deputy)['state']['count'],0)
        self.assertEqual(len(self.notifications(self.deputy)['items']),len(original))

    def test_notification_does_not_go_to_pending_or_removed_members(self):
        """글쓴이·비회원·대기자·강제 탈퇴자는 새 글 알림 수신 대상이 아니다."""
        self.enroll()
        self.post(self.other,self.board+'/join')
        self.post(self.owner,self.board+'/posts/new',title='가입 멤버용 글',body='본문')
        self.assertEqual(self.notifications(self.other)['items'],[])
        self.assertEqual(sum(item['message'].endswith('을 올렸어요.') for item in self.notifications(self.deputy)['items']),1)
        self.post(self.owner,self.board+'/members/2222',action='remove')
        before=len(self.notifications(self.deputy)['items'])
        self.post(self.owner,self.board+'/posts/new',title='탈퇴 후 글',body='본문')
        self.assertEqual(len(self.notifications(self.deputy)['items']),before)
