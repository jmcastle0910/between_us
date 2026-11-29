const flow = document.getElementById("flow");
// 최초 안내·관심 설정·시간표 편집을 같은 템플릿의 data-scene으로 전환한다.
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
let busy = false,
  entries = [],
  editingId = null;
// 수정 부분 1: HTTP 접속에서도 시간표를 추가할 수 있도록 임시 ID를 생성한다.
let temporaryIdSequence = 0;

function createScheduleId() {
  // 지원하는 환경에서는 브라우저의 UUID 생성 기능을 사용한다.
  const browserCrypto = globalThis.crypto;
  if (typeof browserCrypto?.randomUUID === "function") {
    return browserCrypto.randomUUID();
  }

  // 일반 HTTP 접속에서는 시간과 순번으로 편집용 임시 ID를 만든다.
  // 같은 순간에 생성하거나 기존 일정과 겹쳐도 중복되지 않도록 확인한다.
  let id;
  do {
    temporaryIdSequence += 1;
    id = `schedule-${Date.now()}-${temporaryIdSequence}`;
  } while (entries.some((entry) => entry.id === id));

  return id;
}
async function scene(name) {
  // 전환 중 연속 클릭을 막으며, 움직임 줄이기 설정에서는 기다리지 않는다.
  if (busy) return false;
  busy = true;
  flow.classList.add("leaving");
  await wait(reduced ? 0 : 380);
  document.querySelectorAll("[data-scene]").forEach((el) => {
    el.hidden = el.dataset.scene !== name;
  });
  flow.classList.remove("leaving");
  document
    .querySelector(`[data-scene="${name}"] h1`)
    ?.focus({ preventScroll: true });
  window.scrollTo(0, 0);
  busy = false;
  return true;
}
document
  .querySelectorAll("[data-next]")
  .forEach((button) =>
    button.addEventListener("click", () => scene(button.dataset.next)),
  );
const preferenceInputs = [
  ...document.querySelectorAll('input[name="category"]'),
];
function updatePreferenceCount() {
  // 최소 1개 선택 안내. 실제 저장 허용 여부는 서버에서도 다시 확인한다.
  const count = preferenceInputs.filter((input) => input.checked).length;
  document.getElementById("preference-count").textContent = count
    ? `${count}개 선택했어요`
    : "하나 이상 골라주세요";
  document.getElementById("preference-error").textContent = "";
}
preferenceInputs.forEach((input) =>
  input.addEventListener("change", updatePreferenceCount),
);
updatePreferenceCount();
document
  .getElementById("save-preferences")
  .addEventListener("click", async (event) => {
    // JSON 저장은 헤더에 CSRF 토큰을 전달한다. 실패해도 선택 내용은 유지한다.
    const selected = preferenceInputs
      .filter((input) => input.checked)
      .map((input) => input.value);
    if (!selected.length) {
      document.getElementById("preference-error").textContent =
        "관심 있는 카테고리를 하나 이상 선택해 주세요.";
      return;
    }
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const response = await fetch("/api/preferences", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]')
            .content,
        },
        body: JSON.stringify({ categories: selected }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "저장하지 못했어요.");
      if (document.body.dataset.preferencesOnly === "true") {
        document.body.classList.add("page-leaving");
        await wait(reduced ? 0 : 400);
        location.assign("/mypage");
      } else await scene("prompt");
    } catch (error) {
      document.getElementById("preference-error").textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
async function load() {
  // 실제 학교 서버 호출이 아닌 우리 앱의 저장/예시 시간표 조회다.
  if (!(await scene("loading"))) return;
  try {
    const [response] = await Promise.all([
      fetch("/api/timetable"),
      wait(reduced ? 0 : 1400),
    ]);
    const data = await response.json();
    if (!response.ok)
      throw new Error(data.error || "시간표를 불러오지 못했어요.");
    entries = data.entries;
    document.getElementById("source").textContent =
      data.source === "demo"
        ? "학교 연동 전 · 예시 시간표입니다. 실제 수업에 맞게 수정해 주세요."
        : "이전에 저장한 내 시간표입니다.";
    render();
    await scene("schedule");
  } catch (error) {
    await scene("prompt");
    document.getElementById("load-error").textContent =
      `${error.message} 다시 시도해 주세요.`;
  }
}
document.getElementById("load").addEventListener("click", load);
const minutes = (value) =>
  Number(value.slice(0, 2)) * 60 + Number(value.slice(3));
function render() {
  // 30분 단위 CSS Grid에 수업을 그린다. 사용자 입력은 textContent로 넣는다.
  const grid = document.getElementById("schedule");
  grid.replaceChildren();
  ["TIME", "월", "화", "수", "목", "금"].forEach((day, i) => {
    const el = document.createElement("div");
    el.className = "day";
    el.textContent = day;
    el.style.gridArea = `1 / ${i + 1}`;
    grid.append(el);
  });
  for (let slot = 0; slot < 24; slot++) {
    const label = document.createElement("div");
    label.className = "time";
    label.textContent = slot % 2 === 0 ? `${8 + slot / 2}:00` : "";
    label.style.gridArea = `${slot + 2} / 1`;
    grid.append(label);
    for (let day = 0; day < 5; day++) {
      const cell = document.createElement("div");
      cell.className = "cell";
      cell.style.gridArea = `${slot + 2} / ${day + 2}`;
      cell.setAttribute("aria-hidden", "true");
      grid.append(cell);
    }
  }
  entries.forEach((entry) => {
    const block = document.createElement("button");
    block.type = "button";
    block.className = "class-block";
    block.style.gridColumn = String(entry.day + 2);
    block.style.gridRow = `${(minutes(entry.start) - 480) / 30 + 2} / ${(minutes(entry.end) - 480) / 30 + 2}`;
    const title = document.createElement("strong");
    title.textContent = entry.title;
    const time = document.createElement("span");
    time.textContent = `${entry.start}–${entry.end}`;
    const place = document.createElement("span");
    place.textContent = entry.place;
    block.append(title, time, place);
    block.setAttribute(
      "aria-label",
      `${["월", "화", "수", "목", "금"][entry.day]}요일 ${entry.title}, ${entry.start}부터 ${entry.end}, 수정`,
    );
    block.addEventListener("click", () => openEditor(entry));
    grid.append(block);
  });
}
const dialog = document.getElementById("editor"),
  form = document.getElementById("class-form");
for (let time = 480; time <= 1200; time += 30) {
  const value = `${String(Math.floor(time / 60)).padStart(2, "0")}:${String(time % 60).padStart(2, "0")}`;
  ["start", "end"].forEach((name) =>
    form.elements[name].add(new Option(value, value)),
  );
}
function openEditor(entry) {
  // editingId가 있으면 수정, 없으면 추가. DB 저장 전까지 entries에 임시 반영한다.
  form.reset();
  editingId = entry?.id || null;
  document.getElementById("dialog-title").textContent = entry
    ? "일정 수정"
    : "일정 추가";
  document.getElementById("delete").hidden = !entry;
  form.elements.title.value = entry?.title || "";
  form.elements.day.value = entry?.day ?? 0;
  form.elements.start.value = entry?.start || "09:00";
  form.elements.end.value = entry?.end || "10:00";
  form.elements.place.value = entry?.place || "";
  document.getElementById("class-error").textContent = "";
  dialog.showModal();
}
document.getElementById("add").addEventListener("click", () => openEditor());
document
  .getElementById("close")
  .addEventListener("click", () => dialog.close());
document.getElementById("delete").addEventListener("click", () => {
  entries = entries.filter((entry) => entry.id !== editingId);
  render();
  dialog.close();
});
form.addEventListener("submit", (event) => {
  // 같은 요일의 시간 겹침과 종료 시간/최대 개수를 미리 안내한다(서버 재검증 있음).
  event.preventDefault();
  const entry = {
    // 수정 부분 1: 기존 일정 ID는 유지하고, 새 일정에만 공통 생성 함수를 사용한다.
    id: editingId || createScheduleId(),
    title: form.elements.title.value.trim(),
    day: Number(form.elements.day.value),
    start: form.elements.start.value,
    end: form.elements.end.value,
    place: form.elements.place.value.trim(),
  };
  let error = "";
  if (!entry.title) error = "일정 이름을 입력해 주세요.";
  else if (entry.start >= entry.end)
    error = "종료 시간은 시작 시간보다 늦어야 해요.";
  else if (
    entries.some(
      (item) =>
        item.id !== editingId &&
        item.day === entry.day &&
        entry.start < item.end &&
        entry.end > item.start,
    )
  )
    error = "이미 등록된 일정과 시간이 겹쳐요.";
  else if (!editingId && entries.length >= 50)
    error = "일정은 최대 50개까지 등록할 수 있어요.";
  document.getElementById("class-error").textContent = error;
  if (error) return;
  entries = entries.filter((item) => item.id !== editingId);
  entries.push(entry);
  render();
  dialog.close();
});
document.getElementById("save").addEventListener("click", async (event) => {
  // 전체 시간표를 한 번에 저장하고 성공한 경우에만 시작 완료 화면으로 이동한다.
  const button = event.currentTarget;
  button.disabled = true;
  document.getElementById("save-error").textContent = "";
  try {
    const response = await fetch("/api/timetable", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]')
          .content,
      },
      body: JSON.stringify({ entries }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "저장하지 못했어요.");
    await scene("ready");
  } catch (error) {
    document.getElementById("save-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
document.querySelectorAll("[data-fade]").forEach((link) =>
  link.addEventListener("click", async (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)
      return;
    event.preventDefault();
    document.body.classList.add("page-leaving");
    await wait(reduced ? 0 : 400);
    location.assign(link.href);
  }),
);
window.addEventListener("pageshow", () =>
  document.body.classList.remove("page-leaving"),
);
if (document.body.dataset.editing === "true") load();
// 일반 첫 안내는 환영부터, 관심 설정 단독 모드는 카테고리 화면부터 시작한다.
else if (document.body.dataset.preferencesOnly === "true") scene("preferences");
