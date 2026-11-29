"""게시글 행동 버튼은 두 화면에서 같은 템플릿과 기존 권한을 사용한다."""
import test_groups as baseline


class ActionLayoutTest(baseline.GroupFlowTest):
    def test_shared_post_buttons_in_board_and_manage(self):
        for path in (self.board,self.manage):
            html=self.owner.get(path).data.decode()
            self.assertIn('/static/css/actions.css',html)
            self.assertIn('class="post-actions"',html)
            self.assertIn('class="action-button action-edit"',html)
            self.assertIn('class="action-button action-delete"',html)
            self.assertIn('aria-label="게시글 수정"',html)
            self.assertIn('aria-label="게시글 삭제"',html)
        self.assertIn('management-post-row',self.owner.get(self.manage).data.decode())

    def test_shared_buttons_preserve_role_visibility(self):
        self.assertNotIn('class="post-actions"',self.other.get(self.board).data.decode())
        self.post(self.deputy,self.board+'/join')
        self.post(self.owner,self.board+'/members/2222',action='approve')
        self.post(self.owner,self.board+'/members/2222',action='deputy')
        for path in (self.board,self.manage):
            html=self.deputy.get(path).data.decode()
            self.assertIn('class="action-button action-edit"',html)
            self.assertNotIn('class="action-button action-delete"',html)
        self.post(self.deputy,self.board+'/posts/new',title='내 게시글',body='내용')
        for path in (self.board,self.manage):
            self.assertEqual(self.deputy.get(path).data.decode().count('class="action-button action-delete"'),1)
