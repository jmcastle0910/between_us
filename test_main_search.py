"""메인 검색 UI와 텍스트 속성의 안전한 렌더링 검사."""
from contextlib import closing
import test_groups as baseline
from app import app
from groups import connect


class MainSearchTest(baseline.GroupFlowTest):
    def test_search_input_and_full_description(self):
        description='공부 '*50+'특별검색어'
        with app.app_context(),closing(connect()) as db,db:
            db.execute('UPDATE gatherings SET description=? WHERE id=?',(description,self.group_id))
        html=self.owner.get('/main').data.decode()
        self.assertIn('id="main-group-query"',html)
        self.assertIn('data-group-search',html)
        self.assertIn('data-search="검증 모임 '+description+' 도서관"',html)

    def test_html_special_characters_are_escaped(self):
        title='책 "읽기" <script>alert(1)</script>'
        with app.app_context(),closing(connect()) as db,db:
            db.execute('UPDATE gatherings SET title=? WHERE id=?',(title,self.group_id))
        html=self.other.get('/main').data.decode()
        self.assertNotIn('<script>alert(1)</script>',html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;',html)
