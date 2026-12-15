"use client";

import { useState } from "react";
import { CheckCheck } from "lucide-react";
import { Popover } from "@/components/ui/Layout";
import type { AttendanceApi } from "@/lib/useAttendance";
import { DEFAULT_PRESENT_TRIGGER, type AttendanceOverview } from "@/lib/attendance";
import { fmtDateTime, parseLocal } from "@/lib/dates";

// '기본값을 출석으로 설정' (F3-R27, 2026-11-27) — 날마다 출결을 넣기 귀찮은 학생용.
// 켜 두면 앱을 켤 때마다(백엔드가 뜰 때) 그 시각까지 끝난 이번 학기 수업 중 입력이 없는 것을 출석으로 적는다. 켜는 순간에도 한 번.
// 앱을 끄지 않고 트레이에 둔 채면 날이 바뀔 때 하루 한 번 더(2026-11-29 사용자 결정 — /api/status 가 날이 바뀐 것을 보면).
// 휴강 · 종강 뒤 · 아직 안 끝난 수업 · 계산 제외 과목은 채우지 않는다. 기본값으로 적은 출석은 점선 칩이고, 칩을 누르면 내가 적은 것이 된다.
// 끌 때 '기본값으로 적은 출석'만 미입력으로 되돌릴 수 있다(내가 고친 것은 그대로).

export function DefaultPresentButton({ data, att }: { data: AttendanceOverview; att: AttendanceApi }) {
  const dp = data.defaultPresent;
  const unchecked = data.totals.unchecked;
  const [busy, setBusy] = useState(false);
  const run = async (enabled: boolean, revert: boolean, close: () => void) => {
    setBusy(true);
    const ok = await att.setDefaultPresent(enabled, revert);
    setBusy(false);
    if (ok) close();
  };
  const last = dp.lastRun;

  return (
    <Popover
      label="기본값을 출석으로"
      width={380}
      trigger={({ open, toggle, ref }) => (
        <button
          ref={ref}
          type="button"
          className={`btn btn-sm ${dp.enabled ? "border-ok text-ok-text" : ""}`}
          aria-haspopup="dialog"
          aria-expanded={open}
          onClick={toggle}
        >
          <CheckCheck aria-hidden />
          {dp.enabled ? "기본값 출석 켜짐" : "기본값을 출석으로"}
        </button>
      )}
    >
      {(close) => (
        <div className="space-y-3 p-4 text-[13px]">
          <div>
            <h2 className="text-[15px] font-bold">기본값을 출석으로</h2>
            <p className="mt-1 text-muted">
              켜 두면 <b className="text-text">앱을 켤 때마다</b>(켜 둔 채라면 <b className="text-text">날이 바뀔 때 하루 한 번</b>) 그때까지 끝난 수업 중 입력하지 않은 것을 모두{" "}
              <b className="text-text">출석</b>으로 적습니다. 날마다 넣지 않아도 되고, <b className="text-text">빠진 날만</b> 결석·지각·공결로 고치면 됩니다.
            </p>
          </div>
          {dp.enabled ? (
            <>
              <p className="rounded-lg bg-surface-2 px-3 py-2 text-muted">
                {last ? (
                  <>
                    마지막으로 채운 때 <span className="num font-semibold text-text">{fmtDateTime(parseLocal(last.at))}</span> ({DEFAULT_PRESENT_TRIGGER[last.trigger] ?? last.trigger}) —{" "}
                    {last.filled}회
                    <br />
                  </>
                ) : null}
                이번 학기에 기본값으로 적은 출석 <b className="num text-text">{dp.filledCount}회</b> (점선 칩)
              </p>
              <div className="flex flex-wrap gap-2">
                <button type="button" className="btn btn-sm flex-1" disabled={busy} onClick={() => void run(false, false, close)}>
                  끄기
                </button>
                {dp.filledCount > 0 && (
                  <button type="button" className="btn btn-ghost btn-sm flex-1" disabled={busy} onClick={() => void run(false, true, close)}>
                    끄고 {dp.filledCount}회 되돌리기
                  </button>
                )}
              </div>
            </>
          ) : (
            <>
              <p className="rounded-lg bg-surface-2 px-3 py-2 text-muted">
                {unchecked > 0 ? (
                  <>
                    지금 켜면 확인하지 않은 수업 <b className="num text-text">{unchecked}회</b>가 바로 출석이 됩니다.
                  </>
                ) : (
                  "지금은 확인하지 않은 수업이 없습니다 — 앞으로 앱을 켤 때와 날이 바뀔 때 채웁니다."
                )}
              </p>
              <button type="button" className="btn btn-primary btn-sm w-full" disabled={busy} onClick={() => void run(true, false, close)}>
                <CheckCheck aria-hidden />
                기본값을 출석으로 설정
              </button>
              {dp.filledCount > 0 && (
                <button type="button" className="btn btn-ghost btn-sm w-full" disabled={busy} onClick={() => void run(false, true, close)}>
                  예전에 기본값으로 적은 출석 {dp.filledCount}회를 미입력으로 되돌리기
                </button>
              )}
            </>
          )}
          <p className="hint">휴강 · 종강 뒤 · 아직 끝나지 않은 수업 · 계산에서 뺀 과목은 채우지 않습니다. 학교 공식 출결 기록이 아닙니다.</p>
        </div>
      )}
    </Popover>
  );
}
