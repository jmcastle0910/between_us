(() => {
  // 공통 헤더가 있는 화면에서만 동작한다. 휴대폰 OS 푸시가 아닌 인앱 알림이다.
  const widget=document.querySelector('[data-notification-widget]');
  if(!widget)return;
  const bell=widget.querySelector('.notification-bell'),panel=widget.querySelector('.notification-panel'),list=widget.querySelector('[data-notification-list]');
  if(!bell||!panel||!list)return;
  const clearButton=widget.querySelector('[data-delete-all]'),errorBox=widget.querySelector('[data-notification-error]')||document.createElement('p');
  // 서버/브라우저에 이전 화면이 남아 있어도 새 삭제 UI의 누락으로 종 버튼을 멈추지 않는다.
  if(!errorBox.parentElement){errorBox.className='notification-error';errorBox.hidden=true;errorBox.setAttribute('role','alert');panel.insertBefore(errorBox,list);}
  let cursor=Number(widget.dataset.cursor)||0,busy=false,deleting=false,revision=0;
  const toasts=document.createElement('div');toasts.className='notification-toasts';toasts.setAttribute('role','status');toasts.setAttribute('aria-live','polite');document.body.append(toasts);
  function applyState(state){
    // 전체 종/내 모임 점과 모임별 점을 동일한 서버의 미확인 상태에 맞춘다.
    document.querySelectorAll('[data-unread-all]').forEach(dot=>dot.hidden=!state.count);
    document.querySelectorAll('[data-unread-group]').forEach(dot=>dot.hidden=!state.groups[dot.dataset.unreadGroup]);
  }
  function toast(notification){
    // 일시 메시지는 최대 3개, 6초 후 제거한다. 사라져도 읽음으로 바뀌지는 않는다.
    const item=document.createElement('div');item.className='notification-toast';item.textContent=notification.message;item.dataset.notificationId=notification.id;toasts.append(item);
    while(toasts.children.length>3)toasts.firstChild.remove();
    setTimeout(()=>item.remove(),6000);
  }
  function render(items){
    // 메시지는 textContent로 출력한다. 알림 클릭의 읽음 처리는 CSRF가 있는 POST 폼이다.
    list.replaceChildren();
    if(clearButton)clearButton.disabled=deleting||!items.length;
    if(!items.length){const empty=document.createElement('p');empty.className='quiet';empty.textContent='쌓인 알림이 없어요.';list.append(empty);return;}
    items.forEach(item=>{
      const form=document.createElement('form');form.method='post';form.action=`/notifications/${item.id}/open`;
      const token=document.createElement('input');token.type='hidden';token.name='csrf_token';token.value=widget.dataset.csrf;
      const button=document.createElement('button');button.className=`notification-entry ${item.read?'read':'unread'}`;button.textContent=item.message;
      const time=document.createElement('time');time.dateTime=item.created_at+'+09:00';time.textContent=item.created_at.replace('T',' ');button.append(time);
      const row=document.createElement('div');row.className='notification-row';
      const remove=document.createElement('button');remove.type='button';remove.className='notification-delete';remove.setAttribute('aria-label','알림 삭제');remove.title='이 알림 삭제';remove.textContent='×';remove.disabled=deleting;
      // 삭제 버튼은 읽음/이동 폼 밖에 둬서 눌러도 게시판으로 이동하지 않게 한다.
      remove.addEventListener('click',()=>deleteItems(item.id));
      form.append(token,button);row.append(form,remove);list.append(row);
    });
  }
  async function refresh(){
    // 숨겨진 탭과 중첩 요청은 건너뛰고, 커서 이후 소식만 일시 메시지로 표시한다.
    if(busy||deleting||document.hidden)return;busy=true;
    const started=revision;
    try{
      const response=await fetch(`/api/notifications?since=${cursor}`,{cache:'no-store'});
      if(!response.ok||response.redirected)return;
      const data=await response.json();if(started!==revision)return;
      applyState(data.state);render(data.items);
      data.new.forEach(toast);cursor=Math.max(cursor,data.cursor);
    }catch(error){/* 연결 복구 후 다음 확인에서 다시 불러온다. */}finally{busy=false;}
  }
  async function deleteItems(id=null){
    if(deleting)return;
    const through=cursor;
    if(id===null&&!confirm('쌓인 알림을 모두 삭제할까요?'))return;
    deleting=true;revision++;errorBox.hidden=true;
    panel.querySelectorAll('.notification-delete,[data-delete-all]').forEach(button=>button.disabled=true);
    try{
      const response=await fetch(id===null?'/api/notifications/delete-all':`/api/notifications/${id}/delete`,{method:'POST',body:new URLSearchParams({csrf_token:widget.dataset.csrf,through:String(through),since:String(cursor)})});
      if(!response.ok||response.redirected)throw new Error('알림을 삭제하지 못했어요. 새로고침 후 다시 시도해 주세요.');
      const data=await response.json();
      // 삭제 후 즉시 서버 상태로 목록/빨간 점을 맞춘다. 늦은 폴링 결과는 revision으로 무시한다.
      deleting=false;applyState(data.state);render(data.items);cursor=Math.max(cursor,data.cursor);
      toasts.querySelectorAll('[data-notification-id]').forEach(item=>{if(id===null?Number(item.dataset.notificationId)<=through:Number(item.dataset.notificationId)===id)item.remove();});
      data.new.forEach(toast);
      (list.querySelector('.notification-delete')||bell).focus({preventScroll:true});
    }catch(error){errorBox.textContent=error.name==='TypeError'?'연결이 끊겼어요. 알림 삭제를 다시 시도해 주세요.':error.message;errorBox.hidden=false;}
    finally{
      deleting=false;panel.querySelectorAll('.notification-delete').forEach(button=>button.disabled=false);
      if(clearButton)clearButton.disabled=!list.querySelector('.notification-entry');
    }
  }
  clearButton?.addEventListener('click',()=>deleteItems());
  bell.addEventListener('click',()=>{panel.hidden=!panel.hidden;bell.setAttribute('aria-expanded',String(!panel.hidden));if(!panel.hidden)refresh();});
  function close(){panel.hidden=true;bell.setAttribute('aria-expanded','false');}
  document.addEventListener('click',event=>{if(!widget.contains(event.target))close();});
  document.addEventListener('keydown',event=>{if(event.key==='Escape'){close();bell.focus();}});
  document.querySelectorAll('[data-confirm]').forEach(button=>button.addEventListener('click',event=>{if(!confirm(button.dataset.confirm))event.preventDefault();}));
  // 확인 창은 UI 편의 장치다. 실제 권한·CSRF는 서버에서 별도로 검사한다.
  const viewed=document.querySelector('[data-read-group]');
  async function markViewed(){
    // 페이지를 열 당시 커서까지만 읽는다. 그 뒤 도착한 소식은 다음 확인까지 남긴다.
    if(!viewed||document.hidden)return;
    try{
      const response=await fetch(`/groups/${viewed.dataset.readGroup}/notifications/read`,{method:'POST',body:new URLSearchParams({csrf_token:widget.dataset.csrf,through:viewed.dataset.through})});
      if(response.ok){document.querySelectorAll(`[data-unread-group="${viewed.dataset.readGroup}"]`).forEach(dot=>dot.hidden=true);await refresh();}
    }catch(error){/* 실패하면 읽지 않은 상태를 보존한다. */}
  }
  markViewed().then(refresh);
  setInterval(refresh,5000);
  // 재접속/탭 복귀 때도 최신 상태를 확인한다. 실패한 요청은 다음 폴링에 재시도한다.
  document.addEventListener('visibilitychange',()=>{if(!document.hidden){markViewed().then(refresh);}});
  window.addEventListener('pageshow',refresh);
})();
