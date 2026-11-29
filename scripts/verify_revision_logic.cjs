/* 브라우저 없이 임시 ID와 검색 안내 조건을 검사한다. */
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const root=path.resolve(process.argv[2] || path.join(__dirname,'..'));
const source=fs.readFileSync(path.join(root,'static/js/onboarding.js'),'utf8');
new vm.Script(source);
assert.match(source,/id:\s*editingId\s*\|\|\s*createScheduleId\(\)/);
const helper=source.slice(source.indexOf('let temporaryIdSequence'),source.indexOf('async function scene'));
function context(crypto,entries=[]) {
  const box={Date:{now:()=>1000}};
  if(crypto!==undefined)box.crypto=crypto;
  const ctx=vm.createContext(box);
  vm.runInContext('let entries='+JSON.stringify(entries)+';let editingId=null;'+helper,ctx);
  return ctx;
}
assert.equal(vm.runInContext('createScheduleId()',context({randomUUID:()=> 'uuid'})),'uuid');
assert.equal(vm.runInContext('createScheduleId()',context({})),'schedule-1000-1');
assert.equal(vm.runInContext('createScheduleId()',context(undefined)),'schedule-1000-1');
assert.equal(new Set(vm.runInContext('Array.from({length:100},()=>createScheduleId())',context({}))).size,100);
assert.equal(vm.runInContext('createScheduleId()',context({},[{id:'schedule-1000-1'}])),'schedule-1000-2');
assert.equal(vm.runInContext("editingId='existing';editingId||createScheduleId()",context({})),'existing');
console.log('PASS: 시간표 ID 6항목');
const main=fs.readFileSync(path.join(root,'static/js/main.js'),'utf8');
new vm.Script(main);
const section=main.slice(main.indexOf('const hasSearchCondition'),main.indexOf('\n}',main.indexOf('const hasSearchCondition')));
for(const [query,category,expected] of [['','all',false],['없는모임','all',true],['','study',true],['   ','all',false]]) {
  const ctx=vm.createContext({input:{value:query},category,empty:{}});
  vm.runInContext(section,ctx);
  assert.equal(ctx.empty.textContent.startsWith('조건에 맞는'),expected);
}
console.log('PASS: 검색 안내 4항목 / JS 문법 2파일');
