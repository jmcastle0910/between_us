"""모임 권한 및 가입 흐름 회귀 검사. 실제 DB 대신 임시 DB 사용."""
import tempfile
import unittest
import re
from datetime import timedelta
from contextlib import closing

from app import app
from groups import connect, local_now


class GroupFlowTest(unittest.TestCase):
    def setUp(self):
        # 각 테스트는 별도 임시 DB를 사용한다. 실제 instance 폴더는 바꾸지 않는다.
        self.directory = tempfile.TemporaryDirectory()
        self.original_path = app.instance_path
        app.instance_path = self.directory.name
        app.config['TESTING'] = True
        self.owner, self.deputy, self.other = [app.test_client() for _ in range(3)]
        for client, student_id in zip((self.owner,self.deputy,self.other),('1111','2222','3333')):
            client.get('/login')
            with client.session_transaction() as session: token=session['csrf_token']
            self.assertEqual(client.post('/login',data={'student_id':student_id,'password':'test','csrf_token':token}).status_code,302)
            with client.session_transaction() as session: token=session['csrf_token']
            client.post('/api/preferences',json={'categories':['study']},headers={'X-CSRF-Token':token})
            client.post('/api/timetable',json={'entries':[]},headers={'X-CSRF-Token':token})
        self.start=(local_now()+timedelta(days=7)).replace(hour=13,minute=0,second=0,microsecond=0)
        response=self.post(self.owner,'/groups/new',title='검증 모임',category='study',description='함께 공부해요',location='도서관',meeting=self.start.isoformat(timespec='minutes'),ends_at=(self.start+timedelta(hours=2)).isoformat(timespec='minutes'),max_members='2',recurrence='once')
        self.board=response.location
        self.group_id=int(self.board.rsplit('/',1)[1])
        self.manage=self.board+'/manage'

    def tearDown(self):
        app.instance_path=self.original_path
        self.directory.cleanup()

    def post(self,client,path,**data):
        # 실제 글쓰기 화면처럼 제출 키를 포함한다. 명시한 키는 중복 요청 검사에 재사용한다.
        if path.endswith('/posts/new') and 'request_key' not in data:
            with client.get(path) as page:
                match=re.search(r'name="request_key" value="([^"]+)"',page.data.decode())
                if match:
                    data['request_key']=match.group(1)
        with client.session_transaction() as session:data['csrf_token']=session['csrf_token']
        response=client.post(path,data=data,buffered=True)
        response.get_data()
        response.close()
        # 큰 multipart 요청은 Werkzeug가 임시 파일로 인코딩하므로 입력 스트림도 닫는다.
        request_stream=response.request.environ.get('wsgi.input')
        if request_stream:
            request_stream.close()
        return response

    def test_full_flow_and_permissions(self):
        self.assertEqual(self.owner.get(self.manage).status_code,200)
        self.assertEqual(self.deputy.get(self.manage).status_code,403)
        self.assertEqual(self.deputy.get(self.board).status_code,200)
        self.assertEqual(self.deputy.post(self.board+'/join').status_code,400)
        self.post(self.deputy,self.board+'/join')
        self.post(self.other,self.board+'/join')
        self.assertIn('승인 대기'.encode(),self.deputy.get('/my-groups').data)
        self.post(self.owner,self.board+'/members/2222',action='approve')
        self.post(self.owner,self.board+'/members/3333',action='approve')
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM memberships WHERE status='approved'").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT status FROM memberships WHERE student_id='3333'").fetchone()[0],'pending')
            initial=db.execute('SELECT id FROM board_posts LIMIT 1').fetchone()[0]
        self.post(self.owner,self.board+'/members/2222',action='deputy')
        self.assertEqual(self.deputy.get(self.manage).status_code,200)
        self.assertEqual(self.post(self.deputy,self.board+'/members/3333',action='approve').status_code,403)
        self.assertEqual(self.post(self.deputy,self.manage,title='불법 변경').status_code,403)
        self.assertEqual(self.post(self.deputy,self.board+f'/posts/{initial}/edit',title='함께하는 공지',body='부관리자도 수정 가능').status_code,302)
        self.post(self.deputy,self.board+'/posts/new',title='부관리자 공지',body='공지 본문')
        self.assertIn('부관리자 공지'.encode(),self.owner.get('/main').data)
        self.assertIn('내 모임의 새로운 이야기'.encode(),self.owner.get('/main').data)
        self.assertEqual(self.post(self.deputy,self.board+f'/posts/{initial}/delete').status_code,403)
        self.post(self.owner,self.board+f'/posts/{initial}/delete')
        self.post(self.owner,self.board+'/members/2222',action='member')
        self.assertEqual(self.deputy.get(self.manage).status_code,403)
        self.assertEqual(self.post(self.deputy,self.board+'/posts/new',title='권한 없음',body='본문').status_code,403)
        self.post(self.deputy,self.board+'/leave')
        self.post(self.owner,self.board+'/members/3333',action='approve')
        self.assertIn('검증 모임'.encode(),self.other.get('/my-groups').data)
        self.post(self.owner,self.board+'/leave')
        self.assertEqual(self.owner.get(self.manage).status_code,200)
        for path in ('/main','/my-groups','/groups/new',self.board,self.manage):
            self.assertEqual(self.owner.get(path).status_code,200)

    def test_reject_cancel_and_validation(self):
        self.assertEqual(self.post(self.owner,'/groups/new',title='',category='bad',max_members='1').status_code,200)
        self.post(self.deputy,self.board+'/join')
        self.post(self.deputy,self.board+'/join')
        self.post(self.owner,self.board+'/members/2222',action='reject',rejection_reason='full')
        self.post(self.deputy,self.board+'/join')
        self.post(self.deputy,self.board+'/leave')
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute("SELECT status FROM memberships WHERE student_id='2222'").fetchone()[0],'left')
        self.assertEqual(app.test_client().get(self.board).status_code,302)
        self.assertEqual(self.owner.get('/groups/9999').status_code,404)


if __name__=='__main__':
    unittest.main()
