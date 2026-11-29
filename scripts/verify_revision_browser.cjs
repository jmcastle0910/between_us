/* 최근 수정의 브라우저 검증. 별도 서버·임시 DB·새 브라우저 세션만 사용한다. */
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {chromium} = require('playwright');

const root = path.resolve(process.argv[2] || path.join(__dirname, '..'));
const output = path.resolve(process.argv[3] || path.join(root, 'docs', 'verification-artifacts'));
const python = process.env.BETWEEN_US_TEST_PYTHON || path.join(root, 'venv', 'bin', 'python');
const executable = process.env.BETWEEN_US_TEST_BROWSER || '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser';
const beforeJs = process.env.BETWEEN_US_BEFORE_JS;
fs.mkdirSync(output, {recursive:true});
const results = {started_at:new Date().toISOString(), scopes:[], checks:[], screenshots:[], limits:[
  '모바일은 390x844 브라우저 에뮬레이션이며 실제 휴대폰·Wi-Fi·Safari 검증이 아니다.',
  '시간표의 HTTP 재현 주소는 별도 테스트 도메인이다. 실제 5002 서버와 데이터는 사용하지 않는다.',
  '수정 전 재현은 선택적으로 지정한 당시 onboarding.js에 한정한다.',
]};
function record(name, detail) { results.checks.push({name, status:'PASS', detail}); console.log('PASS: '+name); }
const serverSource = [
  'import json, signal, sys, tempfile',
  'sys.path.insert(0, sys.argv[1])',
  'from app import app',
  'from werkzeug.serving import make_server',
  'def stop(*args):',
  '    raise SystemExit(0)',
  'signal.signal(signal.SIGTERM, stop)',
  'with tempfile.TemporaryDirectory(prefix="between-us-browser-") as directory:',
  '    app.instance_path = directory',
  '    app.config.update(TESTING=False, SECRET_KEY="isolated-browser-verification")',
  '    server = make_server("127.0.0.1", 0, app)',
  '    print(json.dumps({"port": server.server_port}), flush=True)',
  '    try:',
  '        server.serve_forever()',
  '    finally:',
  '        server.server_close()',
].join('\n');

async function login(page, origin, studentId) {
  await page.goto(origin+'/login', {waitUntil:'domcontentloaded'});
  await page.locator('#student-id').fill(studentId);
  await page.locator('#password').fill('test');
  await Promise.all([
    page.waitForURL(/\/welcome/),
    page.locator('button[type="submit"]').click(),
  ]);
}
async function showSchedule(page, origin, studentId) {
  await login(page, origin, studentId);
  await page.locator('[data-next="intro"]').click();
  await page.locator('[data-next="preferences"]').click();
  await page.locator('input[name="category"][value="study"]').check();
  await page.locator('#save-preferences').click();
  await page.locator('#load').click();
  await page.locator('[data-scene="schedule"]').waitFor({state:'visible'});
}
async function fillEntry(page, title, start='16:00', end='17:00') {
  await page.locator('#add').click();
  await page.locator('#class-form input[name="title"]').fill(title);
  await page.locator('#class-form select[name="day"]').selectOption('4');
  await page.locator('#class-form select[name="start"]').selectOption(start);
  await page.locator('#class-form select[name="end"]').selectOption(end);
  await page.locator('#class-form input[name="place"]').fill('테스트 도서관');
}
async function screenshot(page, name) {
  await page.screenshot({path:path.join(output,name),fullPage:true});
  results.screenshots.push(name);
}

(async () => {
  let server, browser;
  try {
    server = spawn(python, ['-B','-u','-c',serverSource,root], {cwd:root,stdio:['ignore','pipe','pipe']});
    let serverDiagnostics = '';
    server.stderr.on('data', chunk => { serverDiagnostics = (serverDiagnostics + chunk).slice(-4000); });
    const port = await new Promise((resolve,reject) => {
      const timer=setTimeout(()=>reject(new Error('테스트 서버 시작 시간 초과')),20000);
      let buffer='';
      server.stdout.on('data',chunk=>{
        buffer+=chunk;
        if(buffer.includes('\n')) {
          try {clearTimeout(timer); resolve(JSON.parse(buffer.split('\n')[0]).port);}
          catch(error) {clearTimeout(timer); reject(error);}
        }
      });
      server.once('error',error=>{clearTimeout(timer);reject(error);});
      server.once('exit',code=>{clearTimeout(timer);reject(new Error('테스트 서버 종료: '+code+'\n'+serverDiagnostics));});
    });
    browser=await chromium.launch({executablePath:executable,headless:true,args:[
      '--disable-gpu','--no-proxy-server','--host-resolver-rules=MAP between-us.test 127.0.0.1',
    ]});
    const insecure='http://between-us.test:'+port;
    if(beforeJs) {
      const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,reducedMotion:'reduce'});
      const page=await context.newPage(), errors=[];
      page.on('pageerror',error=>errors.push(error.message));
      await page.route(/https:\/\/fonts\.(googleapis|gstatic)\.com\//,route=>route.abort());
      await page.route('**/static/js/onboarding.js',route=>route.fulfill({
        contentType:'application/javascript',body:fs.readFileSync(beforeJs,'utf8'),
      }));
      await showSchedule(page,insecure,'3333');
      const environment=await page.evaluate(()=>({secure:window.isSecureContext,uuid:typeof crypto.randomUUID}));
      assert.equal(environment.secure,false);
      assert.equal(environment.uuid,'undefined');
      const count=await page.locator('.class-block').count();
      await fillEntry(page,'수정 전 HTTP 재현');
      await page.locator('#class-form button[type="submit"]').click();
      await page.waitForTimeout(200);
      assert.equal(await page.locator('.class-block').count(),count);
      assert.ok(errors.some(message=>message.includes('randomUUID')));
      await screenshot(page,'before-http-error.png');
      record('수정 전 HTTP 시간표 추가 오류 재현', {environment,error:errors.find(message=>message.includes('randomUUID')),source:beforeJs});
      const beforeMain = path.join(path.dirname(beforeJs),'main.js');
      if(fs.existsSync(beforeMain)) {
        const token=await page.locator('meta[name="csrf-token"]').getAttribute('content');
        // 브라우저 안에서 요청해야 테스트 도메인의 호스트 매핑도 적용된다.
        const savedStatus=await page.evaluate(async token=>{
          const response=await fetch('/api/timetable',{
            method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':token},
            body:JSON.stringify({entries:[]}),
          });
          return response.status;
        },token);
        assert.equal(savedStatus,200);
        await page.route('**/static/js/main.js',route=>route.fulfill({
          contentType:'application/javascript',body:fs.readFileSync(beforeMain,'utf8'),
        }));
        await page.goto(insecure+'/main?q='+encodeURIComponent('없는모임검증'),{waitUntil:'domcontentloaded'});
        await page.locator('[data-search-empty]').waitFor({state:'visible'});
        assert.ok((await page.locator('[data-search-empty]').innerText()).startsWith('아직 활동 중인'));
        await screenshot(page,'before-search-wrong-message.png');
        record('수정 전 검색 조건 안내 오류 재현',{source:beforeMain});
      }
      await context.close();
    }
    for(const mode of [
      {name:'desktop',width:1365,height:900,origin:'http://127.0.0.1:'+port,student:'1111',mobile:false},
      {name:'mobile-http',width:390,height:844,origin:insecure,student:'2222',mobile:true},
    ]) {
      const context=await browser.newContext({viewport:{width:mode.width,height:mode.height},isMobile:mode.mobile,hasTouch:mode.mobile,reducedMotion:'reduce'});
      const page=await context.newPage(), errors=[];
      page.on('pageerror',error=>errors.push(error.message));
      await page.route(/https:\/\/fonts\.(googleapis|gstatic)\.com\//,route=>route.abort());
      await showSchedule(page,mode.origin,mode.student);
      const environment=await page.evaluate(()=>({secure:window.isSecureContext,uuid:typeof crypto.randomUUID}));
      assert.equal(environment.secure,!mode.mobile);
      results.scopes.push({name:mode.name,viewport:{width:mode.width,height:mode.height},environment});
      record(mode.name+': 로그인·관심 선택·시간표 불러오기',environment);
      const initial=await page.locator('.class-block').count();
      const title=mode.name+' 추가 일정', edited=mode.name+' 수정 일정';
      await fillEntry(page,title);
      await page.locator('#class-form button[type="submit"]').click();
      assert.equal(await page.locator('.class-block').count(),initial+1);
      const block=page.locator('.class-block').filter({hasText:title});
      await block.click();
      await page.locator('#class-form input[name="title"]').fill(edited);
      await page.locator('#class-form button[type="submit"]').click();
      assert.equal(await page.locator('.class-block').count(),initial+1);
      assert.equal(await page.locator('.class-block').filter({hasText:edited}).count(),1);
      record(mode.name+': 일정 추가·수정 및 개수 유지');
      await fillEntry(page,'겹침 거부', '16:30','17:30');
      await page.locator('#class-form button[type="submit"]').click();
      assert.ok((await page.locator('#class-error').innerText()).includes('겹쳐'));
      assert.equal(await page.locator('.class-block').count(),initial+1);
      await page.locator('#close').click();
      record(mode.name+': 겹치는 일정 거부');
      await fillEntry(page,'삭제 대상','18:00','19:00');
      await page.locator('#class-form button[type="submit"]').click();
      await page.locator('.class-block').filter({hasText:'삭제 대상'}).click();
      await page.locator('#delete').click();
      assert.equal(await page.locator('.class-block').count(),initial+1);
      record(mode.name+': 선택한 일정만 삭제');
      await screenshot(page,mode.name+'-timetable.png');
      await page.locator('#save').click();
      await page.locator('[data-scene="ready"]').waitFor({state:'visible'});
      await page.locator('a[href="/main"][data-fade]').click();
      await page.waitForURL(/\/main/);
      await page.goto(mode.origin+'/timetable',{waitUntil:'domcontentloaded'});
      await page.locator('[data-scene="schedule"]').waitFor({state:'visible'});
      assert.equal(await page.locator('.class-block').filter({hasText:edited}).count(),1);
      await page.reload({waitUntil:'domcontentloaded'});
      await page.locator('[data-scene="schedule"]').waitFor({state:'visible'});
      assert.equal(await page.locator('.class-block').filter({hasText:edited}).count(),1);
      record(mode.name+': 전체 저장·재진입·새로고침 후 유지');
      for(const query of ['?q='+encodeURIComponent('없는모임검증'),' ?category=book'.trim(),'']) {
        await page.goto(mode.origin+'/main'+query,{waitUntil:'domcontentloaded'});
        const empty=page.locator('[data-search-empty]');
        await empty.waitFor({state:'visible'});
        assert.equal((await empty.innerText()).startsWith('조건에 맞는'),query!=='');
        if(query.startsWith('?q=')) await screenshot(page,mode.name+'-search-no-result.png');
        await page.reload({waitUntil:'domcontentloaded'});
        await empty.waitFor({state:'visible'});
        assert.equal((await empty.innerText()).startsWith('조건에 맞는'),query!=='');
      }
      record(mode.name+': 검색어·카테고리·전체 빈 결과 문구 및 새로고침');
      await screenshot(page,mode.name+'-empty-main.png');
      const layout=await page.evaluate(()=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth}));
      assert.ok(layout.scrollWidth<=layout.width+1);
      await page.goto(mode.origin+'/timetable',{waitUntil:'domcontentloaded'});
      await page.locator('[data-scene="schedule"]').waitFor({state:'visible'});
      const timetableLayout=await page.evaluate(()=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth}));
      assert.ok(timetableLayout.scrollWidth<=timetableLayout.width+1);
      assert.deepEqual(errors,[]);
      record(mode.name+': 메인·시간표 가로 넘침 없음 / JS 예외 없음',{main:layout,timetable:timetableLayout});
      await context.close();
    }
    results.status='PASS';
  } catch(error) {
    results.status='FAIL';results.error=error.stack;console.error(error.stack);process.exitCode=1;
  } finally {
    if(browser)await browser.close();
    if(server && server.exitCode === null) {
      const exited=new Promise(resolve=>server.once('exit',resolve));
      server.kill('SIGTERM');
      await Promise.race([exited,new Promise(resolve=>setTimeout(resolve,3000))]);
    }
    results.finished_at=new Date().toISOString();
    fs.writeFileSync(path.join(output,'browser-results.json'),JSON.stringify(results,null,2)+'\n');
    console.log('RESULT: '+results.status+' / '+results.checks.length+' checks');
  }
})();
