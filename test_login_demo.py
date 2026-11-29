"""반복 시연 계정은 안내를 다시 보되 기존 데이터를 유지한다."""
import tempfile
import unittest
from app import app, read_preferences


class LoginDemoTest(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.original=app.instance_path
        app.instance_path=self.directory.name
        app.config['TESTING']=True
        self.client=app.test_client()

    def tearDown(self):
        app.instance_path=self.original
        self.directory.cleanup()

    def token(self):
        with self.client.session_transaction() as session:
            return session['csrf_token']

    def login(self,student_id):
        self.client.get('/login')
        return self.client.post('/login',data={'student_id':student_id,'password':'test','csrf_token':self.token()})

    def complete(self):
        headers={'X-CSRF-Token':self.token()}
        self.client.post('/api/preferences',json={'categories':['study']},headers=headers)
        self.client.post('/api/timetable',json={'entries':[]},headers=headers)

    def logout(self):
        self.client.post('/logout',data={'csrf_token':self.token()})

    def test_3333_replays_each_login_without_erasing_data(self):
        for _ in range(2):
            response=self.login('3333')
            self.assertEqual(response.location,'/welcome?preview=1')
            self.assertEqual(self.client.get(response.location).status_code,200)
            self.complete()
            self.assertEqual(self.client.get('/main').status_code,200)
            self.logout()
        self.login('3333')
        self.assertEqual(self.client.get('/api/timetable').get_json()['entries'],[])
        with self.client:
            self.client.get('/main')
            self.assertEqual(read_preferences(),['study'])

    def test_other_account_retains_normal_login(self):
        for student_id in ('1111','2222'):
            with self.subTest(student_id=student_id):
                self.assertEqual(self.login(student_id).location,'/welcome')
                self.complete()
                self.logout()
                response=self.login(student_id)
                self.assertEqual(response.location,'/welcome')
                self.assertEqual(self.client.get(response.location).location,'/main')
                self.logout()


if __name__=='__main__':
    unittest.main()
