"use client";

import { useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { CalendarX2, ChevronDown, ExternalLink, PencilLine, TriangleAlert } from "lucide-react";
import { Chip } from "@/components/ui/Chip";
import { ProgressBar } from "@/components/ui/Progress";
import { LevelBadge } from "./AttendanceChips";
import { SessionList } from "./SessionList";
import type { AttendanceApi } from "@/lib/useAttendance";
import { LEVEL_BAR, md, num, ratioLabel, type AttCourse, type PeriodView, type SemesterInfo } from "@/lib/attendance";
import { navigateQuery } from "@/lib/useQueryState";

// 과목별 현황 카드 (F3-S01·S02·S05) — 막대(결석 횟수 / 허용 횟수) · 남은 여유 · 상태 배지(글자 병기) · 근거 줄 · 누적 직접 수정.
// 단위는 '회'(수업한 날). 공지에서 휴강을 찾았지만 걸 날짜를 못 찾은 것은 카드 안에 '확인 필요'로 링크만 띄운다.
// 종강(F3-R18) — e클래스 종강 공지·내가 지정한 마지막 수업 날이 있으면 '종강 12/9 · 그 뒤 N회 휴강' 줄과 [적용 안 함]. 펼치면 '종강일 지정'.
// 위험·초과는 테두리를 강조하고 목록 맨 위로(8-3). 시간표가 없으면 숫자 대신 '—' 와 입력 버튼(F3-S10).

export function CourseStatusCard({
  course: c,
  att,
  periods,
  sem,
  expanded,
}: {
  course: AttCourse;
  att: AttendanceApi;
  periods: PeriodView | null;
  sem?: SemesterInfo;
  expanded: boolean;
}) {
  const s = c.summary;
  const noTable = !c.timetable.meetings.length;
  const hot = s.level === "danger" || s.level === "over";
  const adj = s.manualAdjust;
  const [endOpen, setEndOpen] = useState(false);
  const toggle = () => navigateQuery({ course: expanded ? null : c.id }, "replace");
  const openEnd = () => {
    if (!expanded) navigateQuery({ course: c.id }, "replace");
    setEndOpen(true);
  };

  return (
    <li
      id={`course-${c.id}`}
      className={`card overflow-hidden ${s.level === "over" ? "border-danger" : hot ? "border-accent" : ""} ${c.excluded ? "opacity-60" : ""}`}
    >
      <div className="p-4 md:p-5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <h3 className="flex min-w-[160px] flex-1 items-center gap-2 text-[16px] font-bold">
            <span className="size-2.5 flex-none rounded-full" style={{ background: c.color ?? "var(--faint)" }} aria-hidden />
            <span className="min-w-0 truncate">{c.short}</span>
            {c.section && <span className="text-[13px] font-medium text-faint">[{c.section}]</span>}
            {c.source === "manual" && (
              <Chip square className="font-medium">
                수기
              </Chip>
            )}
            {c.excluded && <Chip tone="neutral">계산 제외</Chip>}
          </h3>
          {noTable ? (
            <span className="flex flex-wrap items-center gap-2 text-[13px] text-muted">
              <span className="num">—</span>
              요일·교시를 넣으면 수업 횟수를 자동으로 셉니다
              <button type="button" className="btn btn-sm" onClick={() => navigateQuery({ tab: "timetable" }, "replace")}>
                입력하기
              </button>
            </span>
          ) : s.level === null ? (
            <span className="text-[13px] text-muted">이번 학기 수업이 없어 계산할 수 없습니다</span>
          ) : (
            <>
              <div className="w-full max-w-[280px] min-w-[140px] flex-1">
                <ProgressBar
                  value={s.effectiveAbsent}
                  max={s.allowed}
                  tone={LEVEL_BAR[s.level]}
                  label={`${c.short} 결석 ${s.effectiveAbsent}회 / 허용 ${num(s.allowed)}회`}
                />
              </div>
              <span className="num text-[14px] whitespace-nowrap">
                결석 {s.effectiveAbsent} / {num(s.allowed)}회
              </span>
              <span className={`text-[13px] whitespace-nowrap ${hot ? "font-semibold text-accent-text" : "text-muted"}`}>
                {s.level === "over" ? `${num(-s.remaining)}회 초과` : `남은 여유 ${s.spareSessions}회`}
              </span>
              <LevelBadge level={s.level} />
            </>
          )}
        </div>
        {!noTable && s.level !== null && (
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[13px] text-muted">
            <span className="num">
              {s.basis}
              <span className="ml-2 text-faint">
                · 한도 {ratioLabel(c.settings.limitRatio)}
                {c.settings.lateToAbsence ? ` · 지각 ${c.settings.lateToAbsence}회 = 결석 1회` : " · 지각 환산 안 함"}
              </span>
            </span>
            <span className="flex flex-wrap items-center gap-2">
              {s.level === "danger" && (
                <span className="inline-flex items-center gap-1 font-semibold text-accent-text">
                  <TriangleAlert className="size-3.5" aria-hidden />한 번 더 빠지면 F
                </span>
              )}
              {(adj.absent !== 0 || adj.late !== 0) && (
                <Chip tone="accent" dashed title="회차 기록과 따로 더한 값">
                  직접 조정 {adj.absent ? `결석 ${adj.absent > 0 ? "+" : ""}${adj.absent}` : ""}
                  {adj.absent && adj.late ? " · " : ""}
                  {adj.late ? `지각 ${adj.late > 0 ? "+" : ""}${adj.late}` : ""}
                </Chip>
              )}
              {s.uncheckedSessions > 0 && <Chip tone="accent">미입력 {s.uncheckedSessions}</Chip>}
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 font-semibold hover:bg-surface-3"
                aria-expanded={expanded}
                aria-controls={`sessions-${c.id}`}
                onClick={toggle}
              >
                결석 {s.absentCount + adj.absent} · 지각 {s.lateCount + adj.late} · 휴강 {s.canceledCount}
                <ChevronDown className={`size-4 transition-transform ${expanded ? "rotate-180" : ""}`} aria-hidden />
              </button>
            </span>
          </div>
        )}
        {!noTable && <EarlyEndLine course={c} att={att} onPick={openEnd} />}
        {c.noticeHints.length > 0 && (
          <ul className="mt-2 space-y-1">
            {c.noticeHints.map((h) => (
              <li key={`${h.url}-${h.date ?? ""}-${h.kind ?? ""}`} className="flex flex-wrap items-center gap-1.5 text-[12px] text-warn-text">
                <TriangleAlert className="size-3.5 flex-none" aria-hidden />
                e클래스 공지
                <NoticeLink reason={h.reason} url={h.url} />— {h.why}.
                {h.kind === "end" ? (
                  <>
                    {" "}
                    일찍 끝났다면 마지막 수업 날을 넣어 주세요
                    {!noTable && (
                      <button type="button" className="btn btn-ghost btn-sm h-7 px-2" onClick={openEnd}>
                        종강일 지정
                      </button>
                    )}
                  </>
                ) : (
                  " 맞는 날에 휴강을 눌러 주세요"
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      <AnimatePresence initial={false}>
        {expanded && !noTable && (
          <motion.div
            key="sessions"
            id={`sessions-${c.id}`}
            initial={{ height: 0 }}
            animate={{ height: "auto" }}
            exit={{ height: 0 }}
            transition={{ type: "spring", bounce: 0, visualDuration: 0.25 }}
            style={{ overflow: "hidden" }}
          >
            <AdjustEditor course={c} att={att} />
            <EndEditor course={c} att={att} sem={sem} open={endOpen} setOpen={setEndOpen} />
            <SessionList course={c} att={att} periods={periods} />
          </motion.div>
        )}
      </AnimatePresence>
    </li>
  );
}

function NoticeLink({ reason, url }: { reason: string | null; url: string | null }) {
  return url ? (
    <a href={url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-0.5 font-semibold underline-offset-2 hover:underline">
      &lsquo;{reason}&rsquo;
      <ExternalLink className="size-3" aria-hidden />
    </a>
  ) : (
    <b>&lsquo;{reason}&rsquo;</b>
  );
}

/** 종강 줄 (F3-R18) — 공지·내가 지정한 마지막 수업 날과 그 뒤 휴강 수. 공지를 잘못 읽었으면 한 번에 무른다. */
function EarlyEndLine({ course: c, att, onPick }: { course: AttCourse; att: AttendanceApi; onPick: () => void }) {
  const e = c.earlyEnd;
  const [busy, setBusy] = useState(false);
  if (!e?.status) return null;
  const run = async (body: Parameters<AttendanceApi["patchCourse"]>[1]) => {
    setBusy(true);
    await att.patchCourse(c.id, body);
    setBusy(false);
  };
  const action = (label: string, body: Parameters<AttendanceApi["patchCourse"]>[1]) => (
    <button type="button" className="btn btn-ghost btn-sm h-7 px-2" disabled={busy} onClick={() => void run(body)}>
      {label}
    </button>
  );
  const notice = e.notice ? <NoticeLink reason={e.notice.reason} url={e.notice.url} /> : null;
  let body: ReactNode;
  if (e.status === "applied" && e.lastDay)
    body = (
      <>
        <b className="font-semibold text-text">종강 {md(e.lastDay)}</b>
        {e.source === "user" ? " — 내가 지정" : <> — e클래스 공지 {notice}</>}
        <span>· 그 뒤 수업 {e.canceledCount}회는 휴강으로 셉니다</span>
        {e.source === "user" ? action("지정 지우기", { earlyEnd: null }) : action("적용 안 함", { earlyEnd: { ignore: true } })}
        {e.source !== "user" && (
          <button type="button" className="btn btn-ghost btn-sm h-7 px-2" onClick={onPick}>
            날짜 고치기
          </button>
        )}
      </>
    );
  else if (e.status === "ignored" && e.candidate)
    body = (
      <>
        e클래스 공지 {notice}의 종강({md(e.candidate.lastDay)})을 적용하지 않았습니다
        {action("다시 적용", { earlyEnd: null })}
      </>
    );
  else if (e.status === "needsConfirm" && e.candidate)
    body = (
      <>
        e클래스 공지 {notice}에 종강({md(e.candidate.lastDay)})이 있지만 {e.candidate.why} — 정말 그날 끝났다면
        {action("이날로 종강", { earlyEnd: { date: e.candidate.lastDay } })}
      </>
    );
  else return null;
  return (
    <p className={`mt-2 flex flex-wrap items-center gap-1.5 text-[12px] ${e.status === "needsConfirm" ? "text-warn-text" : "text-muted"}`}>
      {e.status === "needsConfirm" ? <TriangleAlert className="size-3.5 flex-none" aria-hidden /> : <CalendarX2 className="size-3.5 flex-none" aria-hidden />}
      {body}
    </p>
  );
}

/** 종강일 지정 (F3-R18) — 공지가 없거나 틀렸을 때 마지막으로 수업한 날을 직접 넣는다. 그 뒤 회차는 모두 휴강으로 센다. */
function EndEditor({
  course: c,
  att,
  sem,
  open,
  setOpen,
}: {
  course: AttCourse;
  att: AttendanceApi;
  sem?: SemesterInfo;
  open: boolean;
  setOpen: (v: boolean) => void;
}) {
  const e = c.earlyEnd;
  const [day, setDay] = useState("");
  const [busy, setBusy] = useState(false);
  const start = () => {
    setDay(e.lastDay ?? e.candidate?.lastDay ?? sem?.end ?? "");
    setOpen(true);
  };
  if (!open)
    return (
      <div className="flex flex-wrap items-center gap-2 border-t border-border bg-surface-2 px-4 py-2 text-[13px] text-muted md:px-5">
        종강:{" "}
        {e.status === "applied" && e.lastDay
          ? `${md(e.lastDay)} (${e.source === "user" ? "내가 지정" : "e클래스 공지"}) — 그 뒤 ${e.canceledCount}회 휴강`
          : `학사일정대로${sem?.end ? ` (${md(sem.end)})` : ""}`}
        <button type="button" className="btn btn-ghost btn-sm ml-auto" onClick={start}>
          <CalendarX2 aria-hidden />
          종강일 지정
        </button>
      </div>
    );
  return (
    <form
      className="flex flex-wrap items-end gap-3 border-t border-border bg-surface-2 px-4 py-3 md:px-5"
      onSubmit={async (ev) => {
        ev.preventDefault();
        setBusy(true);
        const ok = await att.patchCourse(c.id, { earlyEnd: { date: day || (e.lastDay ?? e.candidate?.lastDay ?? sem?.end ?? "") } });
        setBusy(false);
        if (ok) setOpen(false);
      }}
    >
      <label className="text-[12px] font-semibold text-muted">
        마지막 수업 날
        <input
          type="date"
          className="field field-sm mt-1 w-[150px]"
          value={day || (e.lastDay ?? e.candidate?.lastDay ?? sem?.end ?? "")}
          min={sem?.start ?? undefined}
          max={sem?.end ?? undefined}
          onChange={(ev) => setDay(ev.target.value)}
          required
        />
      </label>
      <p className="min-w-[200px] flex-1 pb-1 text-[12px] text-faint">
        교수님이 학사일정보다 일찍 종강했다면 마지막으로 수업한 날을 넣으세요. 그 뒤 회차는 모두 휴강으로 셉니다 — 실제로 수업한 날은 회차 목록에서 휴강을 다시 눌러 풀면 됩니다.
      </p>
      {e.source === "user" && (
        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={async () => (await att.patchCourse(c.id, { earlyEnd: null })) && setOpen(false)}>
          지정 지우기
        </button>
      )}
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>
        취소
      </button>
      <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
        저장
      </button>
    </form>
  );
}

/** 누적 직접 수정 (F3-R23·S05) — 몇 주 밀렸을 때 회차를 하나씩 누르지 않고 숫자만 맞춘다. 기록과의 차이만 '직접 조정'으로 저장. */
function AdjustEditor({ course: c, att }: { course: AttCourse; att: AttendanceApi }) {
  const s = c.summary;
  const recAbsent = s.absentCount;
  const recLate = s.lateCount;
  const [open, setOpen] = useState(false);
  const [absent, setAbsent] = useState(recAbsent + c.adjust.absent);
  const [late, setLate] = useState(recLate + c.adjust.late);
  const [busy, setBusy] = useState(false);

  if (!open)
    return (
      <div className="flex flex-wrap items-center gap-2 border-t border-border bg-surface-2 px-4 py-2 text-[13px] text-muted md:px-5">
        회차 기록: 출석 {s.presentCount}
        {s.defaultPresentCount > 0 && ` (기본값 ${s.defaultPresentCount})`} · 결석 {recAbsent} · 지각 {recLate}
        {s.convertedCount > 0 && ` (→ 결석 ${s.convertedCount}회로 환산)`} · 공결 {s.excusedCount} · 휴강 {s.canceledCount}
        {s.autoCanceledCount > 0 && ` (자동 ${s.autoCanceledCount})`}
        <button
          type="button"
          className="btn btn-ghost btn-sm ml-auto"
          onClick={() => {
            setAbsent(recAbsent + c.adjust.absent);
            setLate(recLate + c.adjust.late);
            setOpen(true);
          }}
        >
          <PencilLine aria-hidden />
          누적 숫자 직접 고치기
        </button>
      </div>
    );

  return (
    <form
      className="flex flex-wrap items-end gap-3 border-t border-border bg-surface-2 px-4 py-3 md:px-5"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        const ok = await att.patchCourse(c.id, { adjust: { absent: absent - recAbsent, late: late - recLate } });
        setBusy(false);
        if (ok) setOpen(false);
      }}
    >
      <label className="text-[12px] font-semibold text-muted">
        결석 (회)
        <input type="number" min={0} max={60} className="field field-sm mt-1 w-[84px]" value={absent} onChange={(e) => setAbsent(Number(e.target.value))} />
      </label>
      <label className="text-[12px] font-semibold text-muted">
        지각 (회)
        <input type="number" min={0} max={60} className="field field-sm mt-1 w-[84px]" value={late} onChange={(e) => setLate(Number(e.target.value))} />
      </label>
      <p className="min-w-[200px] flex-1 pb-1 text-[12px] text-faint">
        회차 기록(결석 {recAbsent} · 지각 {recLate})과의 차이만 &lsquo;직접 조정&rsquo;으로 더합니다. 회차 기록은 바뀌지 않습니다.
      </p>
      {(c.adjust.absent !== 0 || c.adjust.late !== 0) && (
        <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={async () => (await att.patchCourse(c.id, { adjust: { absent: 0, late: 0 } })) && setOpen(false)}>
          조정 지우기
        </button>
      )}
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>
        취소
      </button>
      <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
        저장
      </button>
    </form>
  );
}
