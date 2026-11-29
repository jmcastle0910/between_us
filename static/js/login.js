// 비밀번호는 저장하지 않는다. 체크한 경우 학번만 이 브라우저에 기억한다.
const form = document.getElementById('login-form');
const studentId = document.getElementById('student-id');
const remember = document.getElementById('remember');
const storageKey = 'between-us.remembered-student-id';
try {
  const savedId = localStorage.getItem(storageKey);
  if (savedId && !studentId.value) {
    studentId.value = savedId;
    remember.checked = true;
  }
} catch (_) { /* 저장소가 차단되어도 로그인은 정상적으로 사용할 수 있다. */ }
form.addEventListener('submit', event => {
  // 중복 클릭을 막고 퇴장 효과 후 기본 폼 POST를 실행한다. 인증은 서버가 담당한다.
  event.preventDefault();
  try {
    if (remember.checked) localStorage.setItem(storageKey, studentId.value.trim());
    else localStorage.removeItem(storageKey);
  } catch (_) { /* 브라우저 저장소 사용 여부와 무관하게 폼을 제출한다. */ }
  form.querySelector('button[type="submit"]').disabled = true;
  document.body.classList.add('login-leaving');
  setTimeout(() => form.submit(), matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 420);
});
window.addEventListener('pageshow', () => {
  // 브라우저 뒤로 가기로 복원된 화면의 로그인 버튼과 전환 효과를 다시 활성화한다.
  document.body.classList.remove('login-leaving');
  form.querySelector('button[type="submit"]').disabled = false;
});
