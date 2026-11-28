// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import markdownit from "../vendor/markdown-it.esm.min.js";

const markdown = markdownit({ html: false, linkify: false });
const openStatuses = new Set(["inbox", "active", "waiting", "blocked"]);
const limit = 4000;

function text(value) {
  return typeof value === "string" ? value : "";
}

function shorten(value, length) {
  if (length <= 0) return "";
  return value.length > length ? `${value.slice(0, length - 1)}…` : value;
}

function vaultPath(value) {
  const path = text(value);
  return /^(?:[\\/]|[a-z][a-z\d+.-]*:)/i.test(path) || path.split(/[\\/]/).includes("..") ? "" : path;
}

function section(title, rows) {
  return rows.length ? `### ${title}\n${rows.join("\n")}` : "";
}

function receiptRows(receipts, { t, formatDate }) {
  return [...receipts].filter(receipt => text(receipt.summary).trim())
    .sort((a, b) => (Date.parse(b.time) || 0) - (Date.parse(a.time) || 0)).slice(0, 5)
    .map(receipt => {
      const summary = shorten(text(receipt.summary).replace(/\r\n?|\n/g, " "), 200);
      const paths = (receipt.refs || []).map(ref => vaultPath(ref.path)).filter(Boolean).slice(0, 4);
      return [receipt.time && formatDate(receipt.time), summary,
        paths.length && t("handoff.sources", { paths: paths.join(", ") })].filter(Boolean).join(" · ");
    }).filter(Boolean).map(row => `- ${row}`);
}

function finish(base, receipts, knowledge, links, ending, t) {
  const build = () => [base, section(t("handoff.receipts"), receipts),
    section(t("handoff.knowledge"), knowledge), section(t("handoff.links"), links)].filter(Boolean).join("\n\n");
  let content = build();
  // Keep the most useful context first, and always reserve room for the instruction.
  for (const rows of [knowledge, receipts]) {
    while (content.length + ending.length + 2 > limit && rows.length) {
      rows.pop();
      content = build();
    }
  }
  const budget = limit - ending.length - 2;
  content = shorten(content, budget);
  return [content, ending].filter(Boolean).join("\n\n");
}

export function projectHandoff(data, options) {
  const { t, formatDate } = options;
  const project = data.project || {};
  const name = text(project.name) || text(project.title);
  const base = [];
  if (name) base.push(`## ${t("handoff.projectTitle", { name })}`);
  const status = [];
  if (project.done != null && project.total != null) {
    status.push(t("handoff.progress", { done: project.done, total: project.total }));
  }
  if (project.last_activity) status.push(t("handoff.lastActivity", { date: formatDate(project.last_activity) }));
  if (status.length) base.push(t("handoff.status", { value: status.join(" · ") }));
  const path = vaultPath(data.note?.path);
  if (path) base.push(t("handoff.projectNote", { path }));
  // A multi-line summary would leave the quote after its first line.
  if (project.summary) base.push(`> ${text(project.summary).replace(/\s+/g, " ").trim().slice(0, 300)}`);
  const tasks = (data.tasks || []).filter(task => openStatuses.has(task.status));
  const rows = tasks.slice(0, 20).map(task => {
    const parts = [`[${task.status}]${task.title ? ` ${task.title}` : ""}`];
    if (task.next_action) parts.push(t("handoff.nextActionInline", { value: task.next_action }));
    const path = vaultPath(task.record?.path);
    if (path) parts.push(path);
    return `- ${parts.join(" · ")}`;
  });
  if (tasks.length > 20) rows.push(t("handoff.moreTasks", { count: tasks.length - 20 }));
  const taskSection = section(t("handoff.openTasks"), rows);
  const knowledge = (data.knowledge || []).slice(0, 5).map(record =>
    [text(record.title), vaultPath(record.path)].filter(Boolean).join(" · ")).filter(Boolean).map(row => `- ${row}`);
  const ending = t("handoff.projectEnding", {
    name: shorten(name, limit - t("handoff.projectEnding", { name: "" }).length - 2),
  });
  return finish([base.join("\n"), taskSection].filter(Boolean).join("\n\n"),
    receiptRows(data.receipts || [], options), knowledge, [], ending, t);
}

function checklist(body) {
  const lines = text(body).replace(/\r\n?/g, "\n").split("\n");
  for (const token of markdown.parse(lines.join("\n"), {})) {
    if (token.type !== "fence" && token.type !== "code_block") continue;
    for (let index = token.map[0]; index < token.map[1]; index++) lines[index] = "";
  }
  return [...lines.join("\n").matchAll(/^[ \t]*- +\[([xX ~])\](?:[ \t]|$)/gm)];
}

export function taskHandoff(record, options) {
  const { t } = options;
  const meta = record.meta || {};
  const base = [];
  if (record.title) base.push(`## ${t("handoff.taskTitle", { title: record.title })}`);
  for (const [key, value] of [["status", meta.status], ["owner", meta.owner], ["nextAction", meta.next_action],
    ["project", record.project], ["path", vaultPath(record.path)]]) {
    if (value) base.push(t(`handoff.${key}`, { value }));
  }
  const boxes = checklist(record.body);
  if (boxes.length) base.push(t("handoff.checklist", {
    done: boxes.filter(match => match[1].toLowerCase() === "x").length, total: boxes.length,
  }));
  const links = (record.links_out || []).map(link => vaultPath(link.path)).filter(Boolean).slice(0, 8).map(path => `- ${path}`);
  return finish(base.join("\n"), receiptRows(record.receipts || [], options), [], links, t("handoff.taskEnding"), t);
}
