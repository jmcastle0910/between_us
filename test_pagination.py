"""모임 12개/글 5개 페이지 제한, 검색 유지, 번호 보정과 제외 조건 검사."""
from contextlib import closing
from datetime import timedelta
from html.parser import HTMLParser
from urllib.parse import urlsplit,parse_qs
import test_groups as baseline
from app import app
from groups import connect


class Elements(HTMLParser):
    def __init__(self,html):
        super().__init__()
        self.cards=[];self.posts=[];self.page_links=[]
        self.feed(html)
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs);classes=attrs.get('class','').split()
        if tag=='a' and 'group-card' in classes:self.cards.append(attrs['href'])
        if tag=='article' and 'board-post' in classes:self.posts.append(attrs)
        if tag=='a' and 'data-group-page' in attrs:self.page_links.append(attrs['href'])


class PaginationTest(baseline.GroupFlowTest):
    def seed_groups(self):
        for number in range(1,27):
            self.post(self.owner,'/groups/new',title=f'페이지 모임 {number:02}',category='book' if number%2 else 'study',description='페이지 검색용',location='도서관',meeting=self.start.isoformat(timespec='minutes'),ends_at=(self.start+timedelta(hours=2)).isoformat(timespec='minutes'),max_members=4,recurrence='once')

    def test_group_pages_main_and_api(self):
        self.seed_groups()
        expected=[12,12,3]
        seen=[]
        for page,count in enumerate(expected,1):
            parsed=Elements(self.owner.get('/groups',query_string={'page':page}).data.decode())
            self.assertEqual(len(parsed.cards),count)
            seen+=parsed.cards
            api=self.owner.get('/api/groups/search',query_string={'page':page}).get_json()
            self.assertEqual(api['count'],27)
            self.assertEqual(api['pagination']['page'],page)
            self.assertEqual(api['pagination']['pages'],3)
            self.assertEqual(len(Elements(api['html']).cards),count)
            self.assertEqual(len(Elements(self.owner.get('/main',query_string={'page':page}).data.decode()).cards),count)
        self.assertEqual(len(set(seen)),27)

    def test_search_category_and_page_links(self):
        self.seed_groups()
        response=self.owner.get('/groups',query_string={'q':'페이지','category':'book','page':2})
        parsed=Elements(response.data.decode())
        self.assertEqual(len(parsed.cards),1)
        self.assertIn('13개의 모임',response.data.decode())
        for link in parsed.page_links:
            args=parse_qs(urlsplit(link).query)
            self.assertEqual(args['q'],['페이지'])
            self.assertEqual(args['category'],['book'])
        html=self.owner.get('/main',query_string={'q':'페이지','category':'book','page':2}).data.decode()
        self.assertEqual(len(Elements(html).cards),1)
        self.assertIn('value="페이지"',html)
        self.assertIn('data-category="book" class="selected"',html)
        self.assertIn('2 / 2 페이지',html)

    def test_invalid_out_of_range_and_empty_pages(self):
        self.seed_groups()
        for value in ('0','-10','bad','9'*100):
            data=self.owner.get('/api/groups/search',query_string={'page':value}).get_json()
            self.assertEqual(data['pagination']['page'],1)
        last=self.owner.get('/api/groups/search',query_string={'page':99999}).get_json()
        self.assertEqual(last['pagination']['page'],3)
        self.assertEqual(len(Elements(last['html']).cards),3)
        empty=self.owner.get('/api/groups/search',query_string={'q':'없는모임','page':3}).get_json()
        self.assertEqual(empty['pagination']['page'],1)
        self.assertEqual(empty['count'],0)
        self.assertEqual(empty['pagination_html'].strip(),'')

    def test_board_posts_five_per_page_and_hidden_posts(self):
        with app.app_context(),closing(connect()) as db,db:
            db.executemany('INSERT INTO board_posts(group_id,author_id,author_name,title,body) VALUES (?,?,?,?,?)',[(self.group_id,'1111','김철수',f'게시글 {i:02}','내용') for i in range(1,12)])
        for page,count in [(1,5),(2,5),(3,2),(999,2)]:
            html=self.owner.get(self.board,query_string={'page':page}).data.decode()
            self.assertEqual(len(Elements(html).posts),count)
            self.assertIn(('3' if page==999 else str(page))+' / 3 페이지',html)
        first=self.owner.get(self.board).data.decode()
        self.assertIn('게시글 11',first)
        self.assertNotIn('게시글 01',first)
        with app.app_context(),closing(connect()) as db,db:
            db.execute("UPDATE board_posts SET deleted=1 WHERE title='게시글 11'")
        self.assertNotIn('게시글 11',self.owner.get(self.board).data.decode())
        self.assertEqual(len(Elements(self.owner.get(self.board,query_string={'page':3}).data.decode()).posts),1)

    def test_deleted_expired_groups_do_not_count(self):
        self.seed_groups()
        with app.app_context(),closing(connect()) as db,db:
            db.execute('UPDATE gatherings SET deleted=1 WHERE id=?',(self.group_id,))
            db.execute("UPDATE gatherings SET ends_at='2000-01-01T00:00:00' WHERE id=(SELECT MAX(id) FROM gatherings)")
        data=self.owner.get('/api/groups/search',query_string={'page':3}).get_json()
        self.assertEqual(data['count'],25)
        self.assertEqual(len(Elements(data['html']).cards),1)
