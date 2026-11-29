"""개인 메뉴 이동 및 모임 게시판 검색 검사."""
import unittest
from contextlib import closing
import test_groups as baseline
from app import app
from groups import connect


class NavigationTest(baseline.GroupFlowTest):
    def test_header_and_mypage(self):
        response=self.owner.get('/main')
        header=response.data.decode().split('<header',1)[1].split('</header>',1)[0]
        self.assertIn('모임 게시판',header)
        self.assertIn('/mypage',header)
        for text in ('내 모임','내 시간표','관심 설정','모임 만들기','로그아웃'):
            self.assertNotIn(text,header)
        for route in ('/mypage','/mypage/groups','/my-groups','/groups'):
            self.assertEqual(self.owner.get(route).status_code,200)
            self.assertEqual(app.test_client().get(route).status_code,302)
        profile=self.owner.get('/mypage').data
        self.assertIn('가입한 모임 1개'.encode(),profile)
        self.assertIn('공부'.encode(),profile)
        self.assertIn('로그아웃'.encode(),profile)

    def test_board_search_and_expired_filter(self):
        self.assertIn('검증 모임'.encode(),self.owner.get('/groups?q=검증&category=study').data)
        self.assertNotIn('검증 모임'.encode(),self.owner.get('/groups?category=book').data)
        self.assertNotIn('검증 모임'.encode(),self.owner.get('/groups?q=없는모임').data)
        with app.app_context(),closing(connect()) as db,db:
            db.execute("UPDATE gatherings SET ends_at='2000-01-01T00:00:00'")
        self.assertNotIn('검증 모임'.encode(),self.owner.get('/groups').data)


if __name__=='__main__':unittest.main()
