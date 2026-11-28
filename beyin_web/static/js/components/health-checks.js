// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
export function checkRows(health, translate = key => key) {
  const rows = [];
  const add = (label, value, extra = {}) => rows.push({ label: `health.checks.${label}`, value, ...extra });
  for (const [field, label] of [["pending_events", "pendingEvents"], ["secrets_redacted", "secretsRedacted"]]) {
    if (health[field] != null) add(label, health[field]);
  }
  if (health.strict_task_issues != null) add("tasks", translate("health.checks.strictIssues", { count: health.strict_task_issues }),
    { warning: health.strict_task_issues > 0 });
  if (health.legacy_done_tasks > 0) add("tasks", translate("health.checks.legacyDone", { count: health.legacy_done_tasks }),
    { description: translate("health.checks.legacyExplanation") });
  if (health.automatic_model_calls != null) add("automaticModelCalls",
    translate(health.automatic_model_calls ? "health.checks.on" : "health.checks.off"));
  if (health.review_due != null) add("reviewDue", health.review_due);
  if (health.knowledge_days != null && health.receipts_since_knowledge != null) add("knowledge",
    translate("health.checks.freshness", { days: health.knowledge_days, count: health.receipts_since_knowledge }));
  if (health.git_backup != null) {
    const backup = health.git_backup;
    const notRepository = backup.reason === "not_git_repository";
    add("backup", backup.status === "ok" ? translate("health.checks.backupPresent") :
      notRepository ? translate("health.checks.notRepository") : backup.status,
    notRepository ? { description: translate("health.checks.zipIndependent") } : {});
  }
  return rows;
}
