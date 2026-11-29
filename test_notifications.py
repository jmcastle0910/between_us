"""실제 데이터를 건드리지 않는 모임 알림·권한 테스트."""
from contextlib import closing
from datetime import timedelta
from app import app
from groups import connect, local_now
from test_groups import GroupFlowTest


class NotificationTest(GroupFlowTest):
    def feed(self,client):
        return client.get('/api/notifications').get_json()

    def enroll(self):
        self.post(self.deputy,self.board+'/join')
        self.post(self.owner,self.board+'/members/2222',action='approve')

    def test_notifications_audience_and_roles(self):
        self.enroll()
        self.assertEqual(self.feed(self.owner)['state']['count'],1)
        self.assertEqual(self.feed(self.deputy)['items'][0]['message'],'검증 모임 · 가입이 승인되었어요.')
        self.assertEqual(self.feed(self.other)['items'],[])
        self.post(self.owner,self.board+'/members/2222',action='deputy')
        self.post(self.deputy,self.board+'/posts/new',title='새 소식',body='함께 만나요')
        owner_feed=self.feed(self.owner)
        self.assertEqual(owner_feed['items'][0]['message'],'검증 모임 · 이영희님이 새 글 ‘새 소식’을 올렸어요.')
        self.assertFalse(any('새 글' in item['message'] for item in self.feed(self.deputy)['items']))
        before=len(self.feed(self.deputy)['items'])
        self.post(self.owner,self.board+'/members/2222',action='member')
        self.assertEqual(len(self.feed(self.deputy)['items']),before+1)
        self.assertIn('해제',self.feed(self.deputy)['items'][0]['message'])
        self.assertEqual(self.post(self.owner,self.board+'/members/2222',action='member').status_code,400)
        self.assertEqual(self.post(self.deputy,self.board+'/posts/new',title='금지',body='본문').status_code,403)

    def test_read_security_and_race(self):
        self.enroll()
        old=self.feed(self.deputy)['items'][0]['id']
        self.assertEqual(self.post(self.other,f'/notifications/{old}/open').status_code,404)
        self.assertEqual(self.deputy.post(self.board+'/notifications/read',data={'through':old}).status_code,400)
        self.post(self.owner,self.board+'/members/2222',action='deputy')
        self.post(self.deputy,self.board+'/notifications/read',through=old)
        self.assertEqual(self.feed(self.deputy)['state']['count'],1)
        self.assertEqual(self.feed(self.owner)['state']['count'],1)
        # GET은 읽음 상태를 바꾸지 않고, 명시적인 확인 POST만 읽음 처리한다.
        self.deputy.get(self.board)
        self.assertEqual(self.feed(self.deputy)['state']['count'],1)
        item=self.feed(self.deputy)['items'][0]
        self.post(self.deputy,f"/notifications/{item['id']}/open")
        self.assertEqual(self.feed(self.deputy)['state']['count'],0)
        self.assertEqual(self.post(self.deputy,self.board+'/notifications/read',through='bad').status_code,400)

    def test_transfer_removal_and_pending_transfer(self):
        self.enroll()
        self.post(self.other,self.board+'/join')
        self.assertEqual(self.post(self.deputy,self.board+'/members/3333',action='transfer').status_code,403)
        self.assertEqual(self.post(self.owner,self.board+'/members/3333',action='transfer').status_code,400)
        self.post(self.owner,self.board+'/members/2222',action='transfer')
        self.assertEqual(self.owner.get(self.manage).status_code,403)
        self.assertEqual(self.deputy.get(self.manage).status_code,200)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute('SELECT owner_id FROM gatherings WHERE id=?',(self.group_id,)).fetchone()[0],'2222')
            self.assertEqual(db.execute("SELECT COUNT(*) FROM memberships WHERE group_id=? AND role='owner' AND status='approved'",(self.group_id,)).fetchone()[0],1)
        self.assertIn('모임장으로',self.feed(self.deputy)['items'][1]['message'])
        self.assertIn('승인 대기',self.feed(self.deputy)['items'][0]['message'])
        self.post(self.deputy,self.board+'/members/1111',action='remove')
        self.assertIn('탈퇴 처리',self.feed(self.owner)['items'][0]['message'])
        self.assertIn('이전 모임의 새 소식'.encode(),self.owner.get('/mypage/groups').data)
        self.assertEqual(self.owner.get(self.manage).status_code,403)
        self.assertEqual(self.post(self.owner,self.board+'/posts/new',title='금지',body='본문').status_code,403)
        self.post(self.deputy,self.board+'/members/3333',action='approve')
        self.assertIn('승인',self.feed(self.other)['items'][0]['message'])

    def test_rejection_and_expired_history(self):
        self.post(self.other,self.board+'/join')
        self.post(self.owner,self.board+'/members/3333',action='reject',rejection_reason='full')
        item=self.feed(self.other)['items'][0]
        self.assertIn('인원이 꽉',item['message'])
        self.assertIn('data-unread-group'.encode(),self.other.get('/mypage/groups').data)
        with app.app_context(),closing(connect()) as db,db:
            db.execute('UPDATE gatherings SET ends_at=? WHERE id=?',((local_now()-timedelta(days=1)).isoformat(timespec='seconds'),self.group_id))
        self.assertNotIn('검증 모임'.encode(),self.other.get('/mypage/groups').data)
        self.assertEqual(self.feed(self.other)['state']['count'],1)
        self.assertEqual(self.post(self.other,f"/notifications/{item['id']}/open").location,'/mypage/groups')
        self.assertEqual(self.feed(self.other)['state']['count'],0)

    def test_other_group_unread_preserved(self):
        self.enroll()
        values=dict(title='두 번째',category='study',description='다른 모임',location='도서관',meeting=self.start.isoformat(timespec='minutes'),ends_at=(self.start+timedelta(hours=2)).isoformat(timespec='minutes'),max_members=3,recurrence='once')
        board2=self.post(self.owner,'/groups/new',**values).location
        self.post(self.deputy,board2+'/join')
        self.post(self.owner,board2+'/members/2222',action='approve')
        self.post(self.deputy,self.board+'/notifications/read',through=99999)
        state=self.feed(self.deputy)['state']
        self.assertEqual(state['count'],1)
        self.assertNotIn(str(self.group_id),state['groups'])
        self.assertIn(board2.rsplit('/',1)[1],state['groups'])
