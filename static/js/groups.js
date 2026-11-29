// 새 탭 열기는 유지하고 일반 링크 이동에만 부드러운 전환을 적용한다.
// 문서에 위임하여 검색으로 새로 삽입된 모임 카드에도 같은 전환을 적용한다.
document.addEventListener('click',event=>{const link=event.target.closest('a[data-fade]');if(!link||event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;event.preventDefault();document.body.classList.add('page-leaving');setTimeout(()=>location.assign(link.href),matchMedia('(prefers-reduced-motion: reduce)').matches?0:400);});
window.addEventListener('pageshow',()=>document.body.classList.remove('page-leaving'));
const logoutForm=document.getElementById('logout-form');
if(logoutForm){
  logoutForm.addEventListener('submit',event=>{event.preventDefault();logoutForm.querySelector('button').disabled=true;document.body.classList.add('page-leaving');setTimeout(()=>logoutForm.submit(),matchMedia('(prefers-reduced-motion: reduce)').matches?0:400);});
  window.addEventListener('pageshow',()=>{logoutForm.querySelector('button').disabled=false;});
}

// 반복 모임은 날짜·시간 대신 요일·시간 및 활동 기간을 입력한다.
// 비활성 필드는 disabled 처리하여 숨겨진 required 필드가 제출을 막지 않게 한다.
document.querySelectorAll('[data-recurrence]').forEach(select=>{
  const form=select.closest('form');
  function toggleSchedule(){
    form.querySelectorAll('[data-schedule]').forEach(section=>{
      const active=section.dataset.schedule===select.value;
      section.hidden=!active;
      section.querySelectorAll('input,select').forEach(input=>{input.disabled=!active;});
    });
  }
  select.addEventListener('change',toggleSchedule);toggleSchedule();
});

document.querySelectorAll('[data-photo-input]').forEach(input=>{
  // 선택 사진은 브라우저 Object URL로 미리보기만 한다. 서버 업로드 검증은 별도다.
  const form=input.closest('form'),preview=form.querySelector('[data-photo-previews]'),error=form.querySelector('[data-photo-error]');
  let objectUrls=[];
  function update(){
    // 사진 재선택/제외 때 기존 URL을 해제해 메모리를 누적하지 않는다.
    objectUrls.forEach(url=>URL.revokeObjectURL(url));objectUrls=[];preview.replaceChildren();
    const files=[...input.files];
    const existing=form.querySelectorAll('input[name="remove_images"]:not(:checked)').length;
    let message='';
    if(files.length+existing>5)message='기존 사진을 포함해서 최대 5장까지 올릴 수 있어요.';
    else if(files.some(file=>file.size>5*1024*1024))message='사진은 장당 5MB 이하로 올려주세요.';
    else if(files.some(file=>!(/\.(jpg|jpeg|png|webp)$/i).test(file.name)))message='사진 확장자는 JPG·JPEG·PNG·WEBP만 허용해요.';
    // 브라우저 검사는 즉시 안내용이다. 서버는 확장자와 실제 바이트를 다시 검사한다.
    else if(files.some(file=>!['image/jpeg','image/png','image/webp'].includes(file.type)))message='JPG·PNG·WEBP 사진을 선택해 주세요.';
    error.textContent=message;input.setCustomValidity(message);
    if(message)return;
    files.forEach(file=>{const figure=document.createElement('figure'),image=document.createElement('img'),caption=document.createElement('figcaption');const url=URL.createObjectURL(file);objectUrls.push(url);image.src=url;image.alt='업로드할 사진 미리보기';caption.textContent=file.name;figure.append(image,caption);preview.append(figure);});
  }
  input.addEventListener('change',update);
  form.querySelectorAll('input[name="remove_images"]').forEach(checkbox=>checkbox.addEventListener('change',update));
  window.addEventListener('pagehide',()=>objectUrls.forEach(url=>URL.revokeObjectURL(url)));
});
