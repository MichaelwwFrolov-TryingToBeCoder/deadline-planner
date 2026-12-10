"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("task-form");
const dialog = byId("task-dialog");
const rows = byId("tasks");
const dateFormat = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", timeZone: "UTC" });
const todayFormat = new Intl.DateTimeFormat("ru-RU", {
  weekday: "long", day: "numeric", month: "long", timeZone: "UTC",
});
const filters = { all: "Все задания", open: "В работе", done: "Выполнено" };
const priorities = { high: "Высокий", normal: "Обычный", low: "Низкий" };
let tasks = [];
let today;
let filter = "all";
let editingId = null;
let saving = false;

async function api(path, method = "GET", data = null) {
  const options = { method };
  if (data !== null) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "Действие не выполнено.");
  return payload;
}

function showFeedback(text, error = false) {
  const feedback = byId("feedback");
  feedback.textContent = text;
  feedback.hidden = !text;
  feedback.classList.toggle("error", error);
}

function render() {
  const complete = tasks.filter((task) => task.completed).length;
  const late = tasks.filter((task) => !task.completed && task.due_date < today).length;
  byId("open-count").textContent = tasks.length - complete;
  byId("late-count").textContent = late;
  byId("done-count").textContent = complete;
  byId("list-title").textContent = filters[filter];

  const visible = tasks.filter((task) => {
    if (filter === "open") return !task.completed;
    if (filter === "done") return task.completed;
    return true;
  });
  rows.replaceChildren(...visible.map(renderTask));
  byId("task-table").hidden = !visible.length;
  byId("empty").hidden = Boolean(visible.length);
  byId("empty").textContent = tasks.length
    ? "Здесь пока нет заданий."
    : "Заданий пока нет. Добавь первое, чтобы увидеть его здесь.";
}

function renderTask(task) {
  const row = byId("task-row").content.firstElementChild.cloneNode(true);
  row.classList.toggle("finished", task.completed);
  const checkbox = row.querySelector(".completed");
  checkbox.checked = task.completed;
  checkbox.setAttribute("aria-label", "Выполнено: " + task.title);
  checkbox.addEventListener("change", async () => {
    checkbox.disabled = true;
    try {
      await mutateTask("/api/tasks/" + task.id + "/completed", "PUT",
        { completed: checkbox.checked }, "Статус обновлён.");
    } finally {
      checkbox.checked = tasks.find((item) => item.id === task.id)?.completed ?? task.completed;
      checkbox.disabled = false;
    }
  });

  row.querySelector(".task-title").textContent = task.title;
  row.querySelector(".task-subject").textContent = task.subject;
  const due = row.querySelector(".due");
  due.dateTime = task.due_date;
  const dueDate = new Date(task.due_date + "T00:00:00Z");
  due.textContent = dateFormat.format(dueDate);
  if (task.due_date.slice(0, 4) !== today.slice(0, 4)) {
    due.textContent += " " + task.due_date.slice(0, 4);
  }
  const dueNote = row.querySelector(".due-note");
  if (!task.completed && task.due_date <= today) {
    dueNote.textContent = task.due_date < today ? "Просрочено" : "Сегодня";
    dueNote.classList.add(task.due_date < today ? "late" : "today");
  }
  const priority = row.querySelector(".priority");
  priority.textContent = priorities[task.priority];
  priority.classList.add(task.priority);
  const edit = row.querySelector(".edit");
  edit.setAttribute("aria-label", "Изменить: " + task.title);
  edit.addEventListener("click", () => openDialog(task));
  const remove = row.querySelector(".delete");
  remove.setAttribute("aria-label", "Удалить: " + task.title);
  remove.addEventListener("click", async () => {
    if (!window.confirm("Удалить задание «" + task.title + "»?")) return;
    remove.disabled = true;
    try {
      await mutateTask("/api/tasks/" + task.id, "DELETE", {}, "Задание удалено.");
    } finally {
      remove.disabled = false;
    }
  });
  return row;
}

async function refresh() {
  const payload = await api("/api/tasks");
  tasks = payload.tasks;
  today = payload.today;
  const label = byId("today-label");
  label.dateTime = today;
  const caption = todayFormat.format(new Date(today + "T00:00:00Z"));
  label.textContent = caption.charAt(0).toUpperCase() + caption.slice(1);
  render();
}

async function mutateTask(path, method, data, message) {
  try {
    await api(path, method, data);
  } catch (error) {
    showFeedback(error.message, true);
    return;
  }
  await updateList(message);
}

async function updateList(message) {
  try {
    await refresh();
    showFeedback(message);
  } catch {
    showFeedback(message + " Не удалось обновить список. Перезагрузи страницу.", true);
  }
}

function openDialog(task = null) {
  form.reset();
  editingId = task?.id ?? null;
  byId("dialog-title").textContent = task ? "Изменить задание" : "Новое задание";
  byId("form-error").hidden = true;
  form.elements.title.value = task?.title ?? "";
  form.elements.subject.value = task?.subject ?? "";
  form.elements.due_date.value = task?.due_date ?? today ?? "";
  form.elements.priority.value = task?.priority ?? "normal";
  dialog.showModal();
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (saving) return;
  saving = true;
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  const errorLabel = byId("form-error");
  errorLabel.hidden = true;
  const taskId = editingId;
  const path = taskId === null ? "/api/tasks" : "/api/tasks/" + taskId;
  try {
    await api(path, taskId === null ? "POST" : "PUT", Object.fromEntries(new FormData(form)));
    dialog.close();
    await updateList(taskId === null ? "Задание добавлено." : "Задание обновлено.");
  } catch (error) {
    errorLabel.textContent = error.message;
    errorLabel.hidden = false;
  } finally {
    saving = false;
    submit.disabled = false;
  }
});

for (const id of ["cancel-dialog", "close-dialog"]) {
  byId(id).addEventListener("click", () => {
    if (!saving) dialog.close();
  });
}
dialog.addEventListener("cancel", (event) => {
  if (saving) event.preventDefault();
});
byId("new-task").addEventListener("click", () => openDialog());

const filterButtons = document.querySelectorAll("[data-filter]");
for (const button of filterButtons) {
  button.addEventListener("click", () => {
    filter = button.dataset.filter;
    for (const candidate of filterButtons) {
      const active = candidate === button;
      candidate.classList.toggle("active", active);
      candidate.setAttribute("aria-pressed", String(active));
    }
    if (today) render();
  });
}

refresh().catch(() => {
  byId("empty").textContent = "Не удалось загрузить список. Перезагрузи страницу.";
});
