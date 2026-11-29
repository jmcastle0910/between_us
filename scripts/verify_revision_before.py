"""당시 보관본의 입력 오류를 별도 프로세스·임시 DB에서 재현한다."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from app import app

records = []
with tempfile.TemporaryDirectory(prefix="between-us-before-") as temporary:
    app.instance_path = temporary
    app.config["TESTING"] = True
    client = app.test_client()
    with client.session_transaction() as session:
        session["csrf_token"] = "valid-token"
    cases = [
        ("비ASCII 로그인 CSRF", lambda: client.post("/login", data={
            "student_id":"1111", "password":"test", "csrf_token":"한글토큰",
        }), "TypeError"),
    ]
    for name, action, expected in cases:
        try:
            action()
        except Exception as error:
            assert type(error).__name__ == expected
            records.append({"case":name,"exception":type(error).__name__,"message":str(error)})
        else:
            raise AssertionError("수정 전 예외가 재현되지 않음: "+name)
    with client.session_transaction() as session:
        session.update(student_id="1111", name="김철수", csrf_token="valid-token")
    cases = [
        ("알림 since 상한 초과", lambda: client.get("/api/notifications?since=9223372036854775808"), "OverflowError"),
        ("알림 전체 삭제 through 상한 초과", lambda: client.post("/api/notifications/delete-all", data={
            "csrf_token":"valid-token","through":"9223372036854775808",
        }), "OverflowError"),
        ("알림 읽음 through 상한 초과", lambda: client.post("/groups/1/notifications/read", data={
            "csrf_token":"valid-token","through":"9223372036854775808",
        }), "OverflowError"),
    ]
    for name, action, expected in cases:
        try:
            action()
        except Exception as error:
            assert type(error).__name__ == expected
            records.append({"case":name,"exception":type(error).__name__,"message":str(error)})
        else:
            raise AssertionError("수정 전 예외가 재현되지 않음: "+name)
result={"snapshot":sys.argv[1],"records":records,"scope":"당시 app.py/groups.py 보관본, 임시 DB"}
Path(sys.argv[2]).write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
print(json.dumps(result,ensure_ascii=False,indent=2))
