const entries = JSON.parse(document.getElementById("entries").textContent);
// 등록 시간표의 평일 08:00~20:00 사이 빈 구간만 계산한다. 모임 자동 추천은 아니다.
const day = new Date().getDay() - 1;
const today = entries
  .filter((entry) => entry.day === day)
  .sort((a, b) => a.start.localeCompare(b.start));
const gaps = [];
let cursor = "08:00";
today.forEach((entry) => {
  if (cursor < entry.start) gaps.push(`${cursor}–${entry.start}`);
  cursor = entry.end;
});
if (cursor < "20:00") gaps.push(`${cursor}–20:00`);
document.getElementById("today").textContent =
  day < 0 || day > 4
    ? "주말이에요. 평일 일정은 내 시간표에서 확인해 보세요."
    : `등록한 일정 기준 · ${gaps.length ? gaps.join(" / ") : "오늘은 일정으로 가득해요."}`;
// 메인 검색도 서버 SQL을 사용한다. 타이핑은 250ms 지연하며 이전 요청/결과를 취소한다.
const discover = document.getElementById("discover-groups");
if (discover) {
  const form = discover.querySelector("[data-group-search]"),
    input = form.querySelector("input[name=q]"),
    clear = form.querySelector("[data-clear-search]");
  const tabs = [...discover.querySelectorAll(".tabs button")];
  const result = discover.querySelector("[data-search-result]"),
    empty = discover.querySelector("[data-search-empty]");
  const pager = discover.querySelector("[data-group-pagination]");
  let category = discover.dataset.category || "all",
    timer,
    controller,
    revision = 0;
  let renderedQuery = input.value.trim(),
    renderedCategory = category;
  async function filter(page = 1) {
    clearTimeout(timer);
    controller?.abort();
    controller = new AbortController();
    const current = ++revision,
      query = input.value.trim();
    // 이전 결과의 페이지를 누르더라도 조건이 바뀌었으면 첫 페이지부터 다시 찾는다.
    if (query !== renderedQuery || category !== renderedCategory) page = 1;
    clear.hidden = !input.value;
    result.textContent = "모임을 찾고 있어요…";
    discover.setAttribute("aria-busy", "true");
    try {
      const params = new URLSearchParams({
        q: query,
        category: category === "all" ? "" : category,
        page: String(page),
      });
      const response = await fetch(`/api/groups/search?${params}`, {
        signal: controller.signal,
        cache: "no-store",
      });
      if (!response.ok || response.redirected)
        throw new Error(
          "모임을 불러오지 못했어요. 로그인 상태와 연결을 확인해 주세요.",
        );
      const data = await response.json();
      if (current !== revision) return;
      // 사용자 원문은 Jinja 자동 이스케이프를 거친 서버 템플릿에서만 HTML로 렌더링한다.
      const container = document.createElement("div");
      container.innerHTML = data.html;
      discover
        .querySelector(".group-grid")
        .replaceWith(container.firstElementChild);
      if (pager) pager.innerHTML = data.pagination_html || "";
      renderedQuery = query;
      renderedCategory = category;
      // 주소에도 조건을 보존하여 새로고침/게시판에서 돌아온 뒤 같은 페이지를 보여준다.
      const url = new URL(location.href);
      url.search = params.toString();
      history.replaceState(null, "", url);
      result.textContent = `${query ? "검색 결과" : "전체 모임"} ${data.count}개`;
      empty.hidden = data.count !== 0;
      empty.textContent =
        query || category !== "all"
          ? "조건에 맞는 모임이 없어요. 검색어를 바꾸거나 다른 카테고리를 선택해 보세요."
          : "아직 활동 중인 모임이 없어요. 첫 만남을 만들어 볼까요?";
    } catch (error) {
      if (current === revision && error.name !== "AbortError")
        result.textContent =
          error.name === "TypeError"
            ? "연결이 끊겼어요. 검색을 다시 시도해 주세요."
            : error.message;
    } finally {
      if (current === revision) discover.removeAttribute("aria-busy");
    }
  }
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    filter();
  });
  input.addEventListener("input", () => {
    // 입력 즉시 이전 결과의 완료 처리를 무효화하고, 마지막 입력 기준으로 한 번 요청한다.
    controller?.abort();
    revision++;
    clear.hidden = !input.value;
    clearTimeout(timer);
    timer = setTimeout(() => filter(1), 250);
  });
  clear.addEventListener("click", () => {
    input.value = "";
    input.focus();
    filter();
  });
  tabs.forEach((button) =>
    button.addEventListener("click", () => {
      category = button.dataset.category;
      const categoryInput = form.querySelector("input[name=category]");
      if (categoryInput)
        categoryInput.value = category === "all" ? "" : category;
      tabs.forEach((tab) => {
        tab.classList.toggle("selected", tab === button);
        tab.setAttribute("aria-pressed", String(tab === button));
      });
      filter();
    }),
  );
  // 이전 화면이 캐시되어 있어도 새 페이징 영역 누락으로 검색 전체가 멈추지 않게 한다.
  pager?.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-group-page]");
    if (
      !link ||
      event.button !== 0 ||
      event.ctrlKey ||
      event.metaKey ||
      event.shiftKey ||
      event.altKey
    )
      return;
    event.preventDefault();
    event.stopPropagation();
    filter(Number(link.dataset.groupPage));
  });
  // 최초 화면은 서버가 렌더링했으므로 중복 요청 없이 결과 없음 상태만 맞춘다.
  empty.hidden = discover.querySelectorAll(".group-card").length !== 0;
  // 수정 부분 4: 새로고침 후에도 검색 조건에 맞는 결과 없음 문구를 표시한다.
  const hasSearchCondition = input.value.trim() !== "" || category !== "all";

  empty.textContent = hasSearchCondition
    ? "조건에 맞는 모임이 없어요. 검색어를 바꾸거나 다른 카테고리를 선택해 보세요."
    : "아직 활동 중인 모임이 없어요. 첫 만남을 만들어 볼까요?";
}
// 공통 링크 전환은 groups.js가 담당한다.
window.addEventListener("pageshow", () =>
  document.body.classList.remove("page-leaving"),
);
// 로그아웃은 마이페이지에서 공통 스크립트로 처리한다.
