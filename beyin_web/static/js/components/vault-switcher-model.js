// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { t } from "../i18n.js";

export function switcherRows(pulse, listing) {
  const view = pulse?.backup_view;
  return [
    { kind: "home", id: "home", label: t("backup.switch.here"), date: null, current: !view },
    ...(listing?.items ?? []).slice(0, 5).map(item => {
      const label = item.vault_name ?? item.file;
      return {
        kind: "backup", id: item.id, label, date: item.created_at,
        current: Boolean(view && label === view.label && item.created_at === view.created_at),
      };
    }),
  ];
}

export function lastBackupAge(last, now) {
  if (last == null) return null;
  const elapsed = new Date(now).getTime() - new Date(last).getTime();
  return Number.isFinite(elapsed) ? Math.max(0, Math.floor(elapsed / 86400000)) : null;
}
