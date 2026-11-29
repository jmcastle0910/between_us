"""알림 삭제의 계정 분리·CSRF·읽음 점·새 알림 보존 검사. 실제 DB는 사용하지 않는다."""
from contextlib import closing
import test_groups as baseline
from app import app
from groups import connect, now_key


class NotificationDeleteTest(baseline.GroupFlowTest):
    def prepare(self):
        self.post(self.deputy,self.board+'/join')
        self.post(self.owner,self.board+'/members/2222',action='approve')
        self.post(self.owner,self.board+'/members/2222',action='deputy')
        self.post(self.owner,self.board+'/posts/new',title='소식',body='본문')

    def feed(self,client):
        return client.get('/api/notifications').get_json()

    def test_individual_delete_updates_state_and_preserves_records(self):
        self.prepare()
        before=self.feed(self.deputy)
        self.assertEqual(before['state']['count'],3)
        item=before['items'][0]
        response=self.post(self.deputy,f"/api/notifications/{item['id']}/delete")
        data=response.get_json()
        self.assertEqual(data['state']['count'],2)
        self.assertNotIn(item['id'],[row['id'] for row in data['items']])
        self.assertEqual(data['cursor'],before['cursor'])
        self.assertEqual(self.post(self.deputy,f"/notifications/{item['id']}/open").status_code,404)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute('SELECT deleted FROM notifications WHERE id=?',(item['id'],)).fetchone()[0],1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM board_posts').fetchone()[0],2)
        self.assertEqual(self.deputy.get('/api/notifications',query_string={'since':0}).get_json()['new'][0]['id'],before['items'][-1]['id'])

    def test_other_account_and_missing_ids_cannot_be_deleted(self):
        self.prepare()
        item=self.feed(self.deputy)['items'][0]
        for client in (self.owner,self.other):
            self.assertEqual(self.post(client,f"/api/notifications/{item['id']}/delete").status_code,404)
        self.assertEqual(self.post(self.deputy,'/api/notifications/99999/delete').status_code,404)
        self.assertEqual(self.feed(self.deputy)['state']['count'],3)

    def test_delete_all_read_unread_and_account_isolation(self):
        self.prepare()
        before=self.feed(self.deputy)
        self.post(self.deputy,f"/notifications/{before['items'][0]['id']}/open")
        self.assertEqual(self.feed(self.deputy)['state']['count'],2)
        for _ in range(2):
            data=self.post(self.deputy,'/api/notifications/delete-all',through=before['cursor']).get_json()
            self.assertEqual(data['items'],[])
            self.assertEqual(data['state']['count'],0)
            self.assertEqual(data['state']['groups'],{})
        self.assertEqual(self.feed(self.owner)['state']['count'],1)
        self.assertEqual(self.feed(self.deputy)['cursor'],before['cursor'])

    def test_bulk_removes_more_than_the_visible_fifty(self):
        with app.app_context(),closing(connect()) as db,db:
            db.executemany('INSERT INTO notifications(recipient_id,group_id,kind,message,created_at) VALUES (?,?,?,?,?)',[('1111',self.group_id,'test',f'소식 {i}',now_key()) for i in range(60)])
        before=self.feed(self.owner)
        self.assertEqual(len(before['items']),50)
        self.assertEqual(before['state']['count'],60)
        data=self.post(self.owner,'/api/notifications/delete-all',through=before['cursor']).get_json()
        self.assertEqual(data['items'],[])
        self.assertEqual(data['state']['count'],0)

    def test_later_notifications_are_preserved(self):
        self.prepare()
        before=self.feed(self.deputy)
        self.post(self.owner,self.board+'/members/2222',action='member')
        data=self.post(self.deputy,'/api/notifications/delete-all',through=before['cursor'],since=before['cursor']).get_json()
        self.assertEqual(len(data['items']),1)
        self.assertEqual(data['state']['count'],1)
        self.assertIn('권한이 해제',data['items'][0]['message'])
        self.assertEqual(len(data['new']),1)

    def test_delete_requires_login_post_csrf_and_valid_cursor(self):
        self.prepare()
        item=self.feed(self.deputy)['items'][0]
        path=f"/api/notifications/{item['id']}/delete"
        self.assertEqual(app.test_client().post(path).status_code,302)
        self.assertEqual(self.deputy.get(path).status_code,405)
        self.assertEqual(self.deputy.post(path).status_code,400)
        self.assertEqual(self.deputy.post('/api/notifications/delete-all').status_code,400)
        for through in ('bad',-1,''):
            self.assertEqual(self.post(self.deputy,'/api/notifications/delete-all',through=through).status_code,400)
        self.assertEqual(self.feed(self.deputy)['state']['count'],3)
