"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Check, RefreshCw, Search } from "lucide-react";
import { useDepartments } from "@/lib/useProfile";
import type { DeptEntry } from "@/lib/profile";
import { fmtShortStamp } from "@/lib/dates";

// 학과 선택기 — 한 입력창에 '인공지능'을 치면 `단과대 › 학과 › 전공` 경로 후보가 뜬다(Frontend-Route 5-2).
// 목록은 교육과정검색에서 받은 학과 마스터(C2_Profile_agent) — 같은 이름의 학과가 여러 단과대에 있어 경로를 늘 보여 준다.
// 고르면 코드로 저장된다(자유 입력 금지, C2-D1).
//
// 교육과정검색은 지금까지 있었던 코드를 모두 준다(없어진 학과 · 같은 이름의 옛 조직 · 의학과 교실 · 도서관). 서버가 줄마다 상태를 붙여 주고
// (C2-R12) 여기서는 **고를 만한 줄만** 보인다: 지금 신입생을 받는 곳 → 최근 10년 안에 받았던 곳(재학생용, '○○학년도 입학생까지').
// 예전 줄은 `예전 학과도 보기`를 눌러야 나온다 — 이미 예전 줄로 저장돼 있으면 그 줄은 맨 위에 그대로 보인다(C2-R10).
// 켜면 고를 만한 줄 아래에 '예전 학과·조직' 묶음으로 붙고 목록이 그 머리로 옮겨 간다 — 한 줄로 이어 붙이면 고를 만한 줄이 많을 때
// (검색어 없이 켜면 300곳이 넘는다) 표시 한도에 밀려 켠 티가 나지 않는다. 한도는 묶음마다 따로 센다.

const MAX_SHOWN = 80; // 묶음(고를 만한 줄 · 예전 줄)마다
const squash = (s: string) => s.replace(/[\s›·]/g, "").toLowerCase();
const RANK = { current: 0, past: 1, old: 2 } as const;
const OLD_LABEL: Record<NonNullable<DeptEntry["why"]>, string> = {
  gone: "개편·폐지",
  dup: "예전 조직 — 같은 이름의 지금 학과가 따로 있습니다",
  org: "학생 소속이 아닌 조직",
  closed: "예전 학과",
  none: "모집 기록 없음",
};

function oldLabel(d: DeptEntry) {
  const why = OLD_LABEL[d.why ?? "none"];
  return d.until ? `${why} · ${d.until}학년도 입학생까지` : why;
}

export function DeptPicker({ value, onChange }: { value: string | null; onChange: (d: DeptEntry) => void }) {
  const { data, entries, error, syncing, sync, reload } = useDepartments();
  const [q, setQ] = useState("");
  const [withOld, setWithOld] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const oldHeadRef = useRef<HTMLLIElement>(null);
  const { top, old } = useMemo(() => {
    const t = squash(q.trim());
    const hit = t ? entries.filter((e) => squash(e.path).includes(t)) : entries;
    // 지금 모집하는 곳 → 최근까지 모집한 곳 순(같은 단계 안에서는 목록 순서 그대로 — sort 는 안정 정렬이다)
    const live = hit.filter((e) => e.status !== "old").sort((a, b) => RANK[a.status] - RANK[b.status]);
    const mine = hit.filter((e) => e.status === "old" && e.code === value); // 이미 저장된 예전 줄 — 늘 맨 위에
    return { top: [...mine, ...live], old: hit.filter((e) => e.status === "old" && e.code !== value) };
  }, [q, entries, value]);
  const oldHits = old.length;
  const shownTop = top.slice(0, MAX_SHOWN);
  const shownOld = withOld ? old.slice(0, MAX_SHOWN) : [];
  const total = top.length + (withOld ? old.length : 0);
  const shownCount = shownTop.length + shownOld.length;

  // 켜면 예전 줄 묶음이 시작하는 곳으로 목록을 옮긴다 (목록 안에서만 — 창 전체를 움직이는 scrollIntoView 는 쓰지 않는다)
  useEffect(() => {
    const list = listRef.current;
    const head = oldHeadRef.current;
    if (withOld && list && head) list.scrollTop += head.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientTop;
  }, [withOld]);

  const row = (d: DeptEntry) => {
    const on = d.code === value;
    const isOld = d.status === "old";
    return (
      <li key={d.code} role="option" aria-selected={on} className="border-b border-border last:border-b-0">
        <button
          type="button"
          onClick={() => onChange(d)}
          className={`flex w-full items-center gap-3 px-4 py-2.5 text-left text-[14px] transition-colors ${on ? "bg-primary-soft" : "hover:bg-surface-2"}`}
        >
          <span className="min-w-0 flex-1">
            <span className={isOld ? "opacity-60" : ""}>
              <span className="text-faint">{d.college} › </span>
              <span className="font-semibold">{d.department}</span>
              {d.major && <span className="text-muted"> › {d.major}</span>}
              {d.note && <span className="ml-1.5 text-[12px] text-faint">({d.note})</span>}
            </span>
            {d.upcoming && <span className="ml-1.5 text-[12px] text-muted">(신설)</span>}
            {d.status === "past" && d.until && <span className="ml-1.5 text-[12px] text-muted">({d.until}학년도 입학생까지)</span>}
            {isOld && <span className="ml-1.5 text-[12px] text-warn-text">({oldLabel(d)})</span>}
          </span>
          {on && <Check className="size-4 flex-none text-primary" aria-hidden />}
        </button>
      </li>
    );
  };

  return (
    <div>
      <label htmlFor="dept-q" className="label">
        학과 검색
      </label>
      <div className="relative">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-faint" aria-hidden />
        <input
          id="dept-q"
          ref={inputRef}
          data-autofocus
          className="field pl-9"
          placeholder="예) 인공지능, 컴퓨터, 경영"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          role="combobox"
          aria-expanded
          aria-controls="dept-list"
          aria-autocomplete="list"
        />
      </div>
      {/* 후보가 있을 때만 listbox — 안내·불러오는 중 줄만 있을 때는 그냥 목록이다(listbox 안에는 option 만 둔다) */}
      <ul
        id="dept-list"
        ref={listRef}
        role={data && shownCount > 0 ? "listbox" : undefined}
        aria-label="학과 후보"
        className="thin-scroll mt-2 max-h-[300px] overflow-y-auto rounded-xl border border-border"
      >
        {error && !data ? (
          <li className="flex flex-col items-center gap-2 px-4 py-6 text-center text-[14px] text-danger-text">
            학과 목록을 불러오지 못했습니다
            <button type="button" className="btn btn-sm" onClick={() => void reload()}>
              다시 시도
            </button>
          </li>
        ) : !data ? (
          Array.from({ length: 5 }, (_, i) => (
            <li key={i} className="border-b border-border px-4 py-3 last:border-b-0">
              <span className="block h-3.5 w-2/3 animate-pulse rounded bg-surface-3" />
            </li>
          ))
        ) : shownCount === 0 ? (
          <li className="flex flex-col items-center gap-2 px-4 py-6 text-center text-[14px] text-faint">
            {oldHits > 0 ? (
              <>
                지금 고를 수 있는 곳에는 없습니다 — 예전 학과·조직에 {oldHits}곳이 있습니다
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    setWithOld(true);
                    inputRef.current?.focus(); // 이 버튼은 눌리면 사라진다 — 초점이 갈 곳을 잃지 않게 검색 칸으로 돌려준다
                  }}
                >
                  예전 학과도 보기
                </button>
              </>
            ) : (
              "찾는 학과가 없습니다 — 다른 낱말로 검색하거나 아래에서 목록을 갱신해 보세요"
            )}
          </li>
        ) : (
          <>
            {shownTop.map(row)}
            {shownOld.length > 0 && (
              // 묶음 머리 — 고르는 줄이 아니다. 내려 보는 동안 위에 붙어 있어 '지금 보는 줄은 예전 것'임을 알린다
              // (z-10: 예전 줄의 흐린 글자(opacity)는 따로 쌓여 그려져서, 순서를 올려 두지 않으면 머리 위로 비친다)
              <li
                ref={oldHeadRef}
                role="presentation"
                className="sticky top-0 z-10 border-b border-border bg-surface-2 px-4 py-1.5 text-[12px] font-semibold text-muted"
              >
                예전 학과·조직 {oldHits}곳{oldHits > MAX_SHOWN ? ` 중 ${MAX_SHOWN}곳` : ""}
              </li>
            )}
            {shownOld.map(row)}
          </>
        )}
      </ul>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] text-faint">
          {data
            ? `${data.year ?? "?"}학년도 교육과정검색 기준 · 고를 수 있는 곳 ${data.count}곳${total > shownCount ? ` · ${total}곳 중 ${shownCount}곳 표시 — 검색어를 더 적어 주세요` : ""} · ${data.source === "local" ? `${fmtShortStamp(data.updatedAt)} 갱신` : "기본 목록"}`
            : "학과 목록을 불러오는 중…"}
        </p>
        <div className="flex flex-wrap items-center gap-1">
          {(oldHits > 0 || withOld) && (
            // 누르면 글자가 바뀌는 버튼 — 상태는 글자가 말한다(aria-pressed 를 같이 달면 '숨기기, 눌림'처럼 두 번 뒤집혀 읽힌다)
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setWithOld((v) => !v)}>
              {withOld ? "예전 학과 숨기기" : `예전 학과·조직 ${oldHits}곳도 보기`}
            </button>
          )}
          <button type="button" className="btn btn-ghost btn-sm" disabled={syncing} onClick={() => void sync()}>
            <RefreshCw className={syncing ? "animate-spin" : ""} aria-hidden />
            {syncing ? "받는 중… (1분쯤)" : "학과 목록 갱신"}
          </button>
        </div>
      </div>
    </div>
  );
}
