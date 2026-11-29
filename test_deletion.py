"""모임 및 게시글 삭제 권한·접근 차단 회귀 검사."""
from contextlib import closing
import test_groups as baseline
from test_group_updates import photo
from app import app
from groups import connect, personal_summary


class DeletionTest(baseline.GroupFlowTest):
    def enroll(self):
        self.post(self.deputy,self.board+'/join')
        self.post(self.owner,self.board+'/members/2222',action='approve')
        self.post(self.owner,self.board+'/members/2222',action='deputy')

    def latest(self):
        with app.app_context(),closing(connect()) as db:
            return db.execute('SELECT * FROM board_posts ORDER BY id DESC LIMIT 1').fetchone()

    def test_deputy_deletes_only_own_posts_and_owner_any(self):
        self.enroll()
        initial=self.latest()['id']
        path=self.board+f'/posts/{initial}/delete'
        self.assertEqual(self.post(self.deputy,path).status_code,403)
        self.assertEqual(self.post(self.other,path).status_code,403)
        self.assertNotIn(f'action="{path}"',self.deputy.get(self.board).data.decode())
        self.assertNotIn(f'action="{path}"',self.deputy.get(self.manage).data.decode())
        self.assertIn(f'action="{path}"',self.owner.get(self.board).data.decode())
        self.post(self.deputy,self.board+'/posts/new',title='부관리자 글',body='본문')
        own=self.latest()['id']
        own_path=self.board+f'/posts/{own}/delete'
        self.assertIn(f'action="{own_path}"',self.deputy.get(self.board).data.decode())
        self.assertEqual(self.deputy.post(own_path).status_code,400)
        self.assertEqual(self.post(self.deputy,own_path).status_code,302)
        self.assertEqual(self.post(self.deputy,own_path).status_code,404)
        self.assertEqual(self.post(self.owner,path).status_code,302)
        self.assertEqual(self.owner.get(self.board+f'/posts/{initial}/edit').status_code,404)
        self.assertNotIn('부관리자 글'.encode(),self.owner.get(self.board).data)
        self.post(self.deputy,self.board+'/posts/new',title='다른 글',body='본문')
        self.assertEqual(self.post(self.owner,self.board+f"/posts/{self.latest()['id']}/delete").status_code,302)

    def test_post_photos_inaccessible_after_deletion(self):
        self.post(self.owner,self.board+'/posts/new',title='사진 글',body='본문',images=(photo(),'test.png'))
        post_id=self.latest()['id']
        with app.app_context(),closing(connect()) as db:
            image=db.execute('SELECT * FROM post_images WHERE post_id=?',(post_id,)).fetchone()
        image_path=self.board+f"/posts/{post_id}/images/{image['id']}"
        with self.other.get(image_path) as response:
            self.assertEqual(response.status_code,200)
        self.post(self.owner,self.board+f'/posts/{post_id}/delete')
        self.assertEqual(self.other.get(image_path).status_code,404)

    def test_group_owner_only_and_deleted_surfaces(self):
        self.enroll()
        self.post(self.other,self.board+'/join')
        self.post(self.owner,self.board+'/posts/new',title='사진 글',body='본문',images=(photo(),'test.png'))
        post_id=self.latest()['id']
        with app.app_context(),closing(connect()) as db:
            image_id=db.execute('SELECT id FROM post_images WHERE post_id=?',(post_id,)).fetchone()[0]
        delete=self.board+'/delete'
        self.assertEqual(self.post(self.deputy,delete).status_code,403)
        self.assertEqual(self.post(self.other,delete).status_code,403)
        self.assertNotIn('모임 삭제하기'.encode(),self.deputy.get(self.manage).data)
        self.assertIn('모임 삭제하기'.encode(),self.owner.get(self.manage).data)
        self.assertEqual(self.owner.post(delete).status_code,400)
        self.assertEqual(self.post(self.owner,delete).status_code,302)
        for client in (self.owner,self.deputy,self.other):
            for path in (self.board,self.manage,self.board+'/posts/new',self.board+f'/posts/{post_id}/edit',self.board+f'/posts/{post_id}/images/{image_id}'):
                self.assertEqual(client.get(path).status_code,404)
            for path in ('/main','/groups','/mypage/groups'):
                self.assertNotIn('검증 모임'.encode(),client.get(path).data)
        for path in (delete,self.board+'/join',self.board+f'/posts/{post_id}/delete'):
            self.assertEqual(self.post(self.owner,path).status_code,404)
        self.assertEqual(self.other.get('/api/notifications').get_json()['items'][0]['message'],'검증 모임 · 모임장에 의해 모임이 삭제되었어요.')
        notification=self.deputy.get('/api/notifications').get_json()['items'][0]['id']
        self.assertEqual(self.post(self.deputy,f'/notifications/{notification}/open').location,'/mypage/groups')
        with self.owner:
            self.owner.get('/mypage')
            self.assertEqual(personal_summary()['joined'],0)
        with app.app_context(),closing(connect()) as db:
            self.assertEqual(db.execute('SELECT deleted FROM gatherings WHERE id=?',(self.group_id,)).fetchone()[0],1)
            self.assertGreater(db.execute('SELECT COUNT(*) FROM board_posts').fetchone()[0],0)

    def test_wrong_group_post_cannot_be_deleted(self):
        with app.app_context(),closing(connect()) as db:
            first=db.execute('SELECT id FROM board_posts LIMIT 1').fetchone()[0]
        from datetime import timedelta
        response=self.post(self.owner,'/groups/new',title='별도 모임',category='book',description='책',location='도서관',meeting=self.start.isoformat(timespec='minutes'),ends_at=(self.start+timedelta(hours=2)).isoformat(timespec='minutes'),max_members=3,recurrence='once')
        self.assertEqual(self.post(self.owner,response.location+f'/posts/{first}/delete').status_code,404)
        self.assertEqual(self.post(self.owner,self.board+'/posts/99999/delete').status_code,404)
