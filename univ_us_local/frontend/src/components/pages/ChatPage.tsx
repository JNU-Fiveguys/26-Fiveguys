"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ArrowRight, CalendarCheck, Download, MessageCircle, Send, Trash2, TriangleAlert } from "lucide-react";
import { Page, PageHeader } from "@/components/ui/Layout";
import { Banner } from "@/components/ui/Feedback";
import { Chip } from "@/components/ui/Chip";
import { ProgressBar } from "@/components/ui/Progress";
import { useToast } from "@/components/ui/Toast";
import { useAppData } from "@/components/app/AppData";
import { DEFAULT_CATEGORIES } from "@/components/events/EventForm";
import { useQueryValue } from "@/lib/useQueryState";
import { api } from "@/lib/api";
import { CHAT_EXAMPLES } from "@/lib/demo";
import type { ChatLocalModel, ChatMsg, ChatPreview, ChatStatus, PreviewEdits } from "@/lib/chat";
import type { CategoryInfo, CategoryKey } from "@/lib/types";
import { addDays, fmtDateTime, fmtTime, parseLocal, toDateStr, toInputDateTime } from "@/lib/dates";

// /chat — 학사 대화(F9). 날짜 구분선이 있는 전체 내역 + 같은 입력창(14-5). 쓰기는 미리보기 카드를 확인해야만 실행된다(14-4).
// 캠퍼스 대화(CA2)는 다른 화면이다 — /campus/chat (pages/CampusChatPage.tsx). 둘은 서로 링크하지 않고 대시보드에서 따로 연다.
// 메시지는 서버(F9_Chat_agent)가 만들어 저장한다 — 화면은 받은 것을 붙인다. 다만 보낸 말은 답을 기다리는 동안
// 먼저 내 말풍선으로 그려 두고(그 아래 '답을 만드는 중'), 서버가 저장한 메시지가 오면 그 자리에서 바꿔 끼운다(14-7).
// 답은 이 PC 안에서 도는 내장 모델이 만든다. 모델 파일은 처음 한 번, 사용자가 눌렀을 때만 내려받는다(ModelSetup).

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** 화면에 그리는 메시지 — k 는 화면 key. 먼저 그린 내 말풍선을 서버 메시지로 바꿔 끼워도 key 가 그대로라 다시 나타나지 않는다 */
type Row = ChatMsg & { k?: string };

/** 서버가 돌려준 메시지 — 같은 id 는 바꿔 끼우고(화면 key 는 그대로), 새 것은 뒤에 붙인다 */
function merge(xs: Row[], incoming: ChatMsg[]): Row[] {
  const byId = new Map(incoming.map((m) => [m.id, m]));
  const have = new Set(xs.map((x) => x.id));
  return [
    ...xs.map((x) => {
      const n = byId.get(x.id);
      return n ? { ...n, k: x.k } : x;
    }),
    ...incoming.filter((m) => !have.has(m.id)),
  ];
}

/** 409 중 서버 상태가 이미 바뀐 경우(만료·이미 처리) — 이력을 다시 받아 카드 상태를 맞춘다 */
const isStale = (msg: string) => msg.includes("만료") || msg.includes("이미 처리");

/** pending 이지만 expiresAt('YYYY-MM-DDTHH:MM:SS' 로컬)이 지났으면 서버를 기다리지 않고 만료로 그린다 */
function shownState(m: ChatPreview, now: number): ChatPreview["state"] {
  if (m.state !== "pending" || !now || !m.expiresAt) return m.state;
  const t = parseLocal(m.expiresAt).getTime();
  return Number.isFinite(t) && t <= now ? "expired" : m.state;
}

export default function ChatPage() {
  const toast = useToast();
  const { status: appStatus, refresh } = useAppData();
  const categories = appStatus?.categories ?? DEFAULT_CATEGORIES;
  const q = useQueryValue("q");
  const [msgs, setMsgs] = useState<Row[]>([]);
  const [chatStatus, setChatStatus] = useState<ChatStatus | null>(null);
  const [local, setLocal] = useState<ChatLocalModel | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [text, setText] = useState("");
  const [thinking, setThinking] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const sentQ = useRef(false);
  const busy = useRef(false);
  const refocus = useRef(false);
  const load = useRef<Promise<ChatStatus> | null>(null);
  const [now, setNow] = useState(0);

  const ready = !!(chatStatus?.available && chatStatus.llmConfigured);
  const locked = !ready || thinking;

  useEffect(() => {
    let alive = true;
    const st = api.chatStatus().catch((): ChatStatus => ({ available: false, llmConfigured: false }));
    const hist = api.chatMessages().catch((e) => {
      toast(errText(e), { tone: "error" });
      return { messages: [] as ChatMsg[] };
    });
    load.current = Promise.all([st, hist]).then(([s, h]) => {
      if (alive) {
        setChatStatus(s);
        setLocal(s.local ?? null);
        setMsgs((xs) => merge(h.messages, xs));
        setLoaded(true);
      }
      return s;
    });
    return () => {
      alive = false;
    };
  }, [toast]);

  // 모델을 내려받는 동안 진행 상황을 1.5초마다 다시 받는다. 끝나면 상태를 새로 받아 입력창을 푼다.
  const downloading = local?.state === "downloading";
  useEffect(() => {
    if (!downloading) return;
    let alive = true;
    const iv = window.setInterval(() => {
      api
        .chatModel()
        .then((m) => {
          if (!alive) return;
          setLocal(m);
          if (m.state !== "downloading")
            return api.chatStatus().then((s) => {
              if (alive) setChatStatus(s);
            });
        })
        .catch(() => {});
    }, 1500);
    return () => {
      alive = false;
      window.clearInterval(iv);
    };
  }, [downloading]);

  const startDownload = async () => {
    try {
      setLocal(await api.chatModelDownload());
    } catch (e) {
      toast(errText(e), { tone: "error" });
    }
  };

  const stopDownload = async () => {
    try {
      setLocal(await api.chatModelCancel());
    } catch (e) {
      toast(errText(e), { tone: "error" });
    }
  };

  // 미리보기 만료 판정용 시계 (15초)
  useEffect(() => {
    const tick = () => setNow(Date.now());
    const t0 = window.setTimeout(tick, 0);
    const iv = window.setInterval(tick, 15000);
    return () => {
      window.clearTimeout(t0);
      window.clearInterval(iv);
    };
  }, []);

  const send = useCallback(async (t: string) => {
    if (busy.current) return;
    busy.current = true;
    setText("");
    // 답을 기다리는 동안 보낸 말을 먼저 보여 준다 — 서버가 저장한 메시지(echo)가 오면 이 말풍선 자리에 바꿔 끼운다
    const tempId = `local-u-${Date.now()}`;
    setMsgs((m) => [...m, { id: tempId, k: tempId, role: "user", text: t, at: toInputDateTime(new Date()) }]);
    setThinking(true);
    try {
      const res = await api.chat(t);
      const echo = res.messages.find((x) => x.role === "user");
      setMsgs((m) =>
        merge(echo ? m.map((x) => (x.id === tempId ? { ...echo, k: tempId } : x)) : m.filter((x) => x.id !== tempId), res.messages),
      );
    } catch (e) {
      // 보낸 말풍선은 그대로 둔다 — 서버는 모델이 실패해도 사용자 메시지를 남긴다(service.turn)
      const msg = errText(e);
      setMsgs((m) => [...m, { id: `local-${Date.now()}`, role: "system", text: msg, at: toInputDateTime(new Date()) }]);
      toast(msg, { tone: "error" });
    } finally {
      busy.current = false;
      refocus.current = true;
      setThinking(false);
    }
  }, [toast]);

  // ?q= (대시보드 대화 카드) — 이력·상태를 받은 뒤 한 번만 보낸다. 쓸 수 없으면 입력창에만 넣어 둔다.
  useEffect(() => {
    if (!q || sentQ.current || !load.current) return;
    sentQ.current = true;
    load.current.then((s) => {
      if (s.available && s.llmConfigured) send(q);
      else setText(q);
    });
  }, [q, send]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [msgs, thinking]);

  // 보내는 동안 잠갔던 입력창으로 포커스를 돌려준다
  useEffect(() => {
    if (!thinking && refocus.current) {
      refocus.current = false;
      input.current?.focus();
    }
  }, [thinking]);

  const clear = async () => {
    try {
      await api.chatClear();
      setMsgs([]);
    } catch (e) {
      toast(errText(e), { tone: "error" });
    }
  };

  const resync = () =>
    api
      .chatMessages()
      .then((h) => setMsgs((m) => merge(m, h.messages)))
      .catch(() => {});

  const fail = (e: unknown) => {
    const msg = errText(e);
    toast(msg, { tone: "error" });
    if (isStale(msg)) return resync();
  };

  const confirm = async (id: string, edits?: PreviewEdits) => {
    let res: { messages: ChatMsg[] };
    try {
      res = await api.chatConfirm(id, edits);
    } catch (e) {
      await fail(e);
      return;
    }
    setMsgs((m) => merge(m, res.messages));
    const sys = res.messages.filter((x) => x.role === "system").map((x) => x.text);
    toast(sys.join(" · ") || "처리했습니다", { tone: "success" });
    // 캘린더 새로고침 실패는 등록 결과와 별개 — 오류 토스트를 띄우지 않는다
    refresh().catch(() => {});
  };

  const cancel = async (id: string) => {
    try {
      const res = await api.chatCancel(id);
      setMsgs((m) => merge(m, res.messages));
    } catch (e) {
      await fail(e);
    }
  };

  return (
    <Page>
      <PageHeader
        icon={<MessageCircle />}
        title="학사 대화"
        subtitle="내 일정·과제·시험·출결·졸업 학점을 묻고 말로 일정을 등록합니다 · 이 PC 안에서 도는 모델이 답합니다"
        actions={
          <button type="button" className="btn btn-ghost btn-sm" onClick={clear}>
            <Trash2 aria-hidden />
            대화 지우기
          </button>
        }
      />
      {chatStatus && !ready && (
        <div className="mb-4">
          {local && local.state !== "off" ? (
            <ModelSetup m={local} onDownload={startDownload} onStop={stopDownload} />
          ) : (
            <Banner tone="neutral">{chatStatus.error ?? "분석 서비스가 설정되지 않았습니다"}</Banner>
          )}
        </div>
      )}
      <div className="card flex min-h-[60vh] flex-col">
        <div className="flex-1 space-y-3 p-4 md:p-6" aria-live="polite">
          {loaded && msgs.length === 0 && (
            <div className="py-10 text-center">
              <p className="mb-3 text-[14px] text-muted">이렇게 물어보세요</p>
              <div className="flex flex-wrap justify-center gap-2">
                {CHAT_EXAMPLES.map((e) => (
                  <button key={e} type="button" className="btn btn-sm" disabled={locked} onClick={() => send(e)}>
                    {e}
                  </button>
                ))}
              </div>
            </div>
          )}
          <AnimatePresence initial={false}>
            {msgs.map((m, i) => {
              const day = m.at.slice(0, 10);
              const divider = i === 0 || msgs[i - 1].at.slice(0, 10) !== day;
              return (
                <motion.div key={m.k ?? m.id} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2 }}>
                  {divider && (
                    <p className="my-4 flex items-center gap-3 text-[12px] font-semibold text-faint">
                      <span className="h-px flex-1 bg-border" />
                      {fmtDateTime(parseLocal(day), false)}
                      <span className="h-px flex-1 bg-border" />
                    </p>
                  )}
                  {m.role === "preview" ? (
                    // state 가 바뀌면(확인·취소·만료) 서버가 준 최종값으로 다시 그린다
                    (() => {
                      const st = shownState(m, now);
                      return <PreviewCard key={st} m={st === m.state ? m : { ...m, state: st }} categories={categories} onConfirm={confirm} onCancel={cancel} />;
                    })()
                  ) : (
                    <Message m={m} />
                  )}
                </motion.div>
              );
            })}
          </AnimatePresence>
          {thinking && (
            <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2 }}>
              <Thinking local={!!chatStatus?.local} />
            </motion.div>
          )}
          {/* 아래 고정 입력창(sticky)에 마지막 말풍선이 가리지 않게 — 맨 끝으로 내릴 때 입력창 높이만큼 더 내린다 */}
          <div ref={end} className="scroll-mb-24" />
        </div>
        <form
          className="sticky bottom-0 flex gap-2 rounded-b-xl border-t border-border bg-surface p-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!locked && text.trim()) send(text.trim());
          }}
        >
          <label htmlFor="chat-in" className="sr-only">
            메시지
          </label>
          <textarea
            id="chat-in"
            ref={input}
            rows={1}
            className="field min-h-[42px] flex-1 resize-none py-2.5"
            placeholder="다음 주 목요일 발표 리허설 저녁 8시"
            value={text}
            disabled={locked}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                if (!locked && text.trim()) send(text.trim());
              }
            }}
          />
          <button type="submit" className="btn btn-primary btn-icon" aria-label="보내기" disabled={locked || !text.trim()}>
            <Send aria-hidden />
          </button>
        </form>
      </div>
    </Page>
  );
}

/** 2889513984 → "2.7GB" */
const fmtGB = (n?: number | null) => (typeof n === "number" ? `${(n / 1024 ** 3).toFixed(1)}GB` : "");
const DOWNLOAD_STEP: Record<string, string> = { server: "실행 파일 받는 중", model: "모델 파일 받는 중", verify: "받은 파일 확인 중" };

/** 내장 모델 준비 — 아직 없으면 [모델 내려받기], 받는 중이면 진행 막대. 준비됐으면 아무것도 그리지 않는다 */
function ModelSetup({ m, onDownload, onStop }: { m: ChatLocalModel; onDownload: () => Promise<void>; onStop: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  };

  if (m.state === "unsupported") return <Banner tone="neutral">{m.message ?? "이 PC 에서는 대화 모델을 쓸 수 없습니다"}</Banner>;

  if (m.state === "downloading") {
    const p = m.progress;
    const pct = p && p.total > 0 ? Math.floor((p.done / p.total) * 100) : 0;
    return (
      <div className="card p-4">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-[14px]">
          <span className="font-semibold">{DOWNLOAD_STEP[p?.what ?? ""] ?? "내려받는 중"}</span>
          <span className="num text-muted">
            {pct}%{p?.what === "model" ? ` · ${fmtGB(p.done)} / ${fmtGB(p.total)}` : ""}
          </span>
        </div>
        <ProgressBar value={p?.done ?? 0} max={p?.total ?? 0} label="대화 모델 내려받기" />
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <p className="text-[13px] text-muted">다른 화면으로 가도 계속 받습니다. 멈췄다가 다시 받으면 이어서 받습니다.</p>
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => run(onStop)}>
            멈춤
          </button>
        </div>
      </div>
    );
  }

  if (m.state !== "absent") return null;
  return (
    <Banner
      tone="primary"
      action={
        <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => run(onDownload)}>
          <Download aria-hidden />
          모델 내려받기{m.model?.bytes ? ` (${fmtGB(m.model.bytes)})` : ""}
        </button>
      }
    >
      대화는 이 PC 안에서 도는 모델이 답합니다. 처음 한 번 모델 파일을 내려받아야 합니다.
      {m.error && <span className="mt-1 block font-normal">{m.error}</span>}
    </Banner>
  );
}

/** 답을 기다리는 동안 — 상대 말풍선 자리에 점 세 개 · '답을 만드는 중' · 기다린 초. 내장 모델이면 CPU 로 계산해 오래 걸린다고 알린다 */
function Thinking({ local }: { local: boolean }) {
  const [sec, setSec] = useState(0);
  useEffect(() => {
    const t0 = Date.now();
    const iv = window.setInterval(() => setSec(Math.floor((Date.now() - t0) / 1000)), 1000);
    return () => window.clearInterval(iv);
  }, []);
  return (
    <div role="status" className="w-fit max-w-[85%] rounded-2xl rounded-bl-md bg-surface-3 px-4 py-3 text-[14px]">
      <p className="flex items-center gap-2 font-semibold">
        <span className="flex items-center gap-1" aria-hidden>
          <span className="size-1.5 animate-bounce rounded-full bg-muted" />
          <span className="size-1.5 animate-bounce rounded-full bg-muted [animation-delay:0.15s]" />
          <span className="size-1.5 animate-bounce rounded-full bg-muted [animation-delay:0.3s]" />
        </span>
        답을 만드는 중
        {/* 초는 1초마다 바뀌므로 화면 읽기 프로그램이 매번 읽지 않게 숨긴다 */}
        {sec > 0 && (
          <span className="num font-normal text-faint" aria-hidden>
            {sec}초
          </span>
        )}
      </p>
      {local && <p className="mt-1 text-[13px] text-muted">이 PC 에서 계산해 수십 초 걸릴 수 있습니다</p>}
    </div>
  );
}

function Message({ m }: { m: Exclude<ChatMsg, ChatPreview> }) {
  if (m.role === "user")
    return <p className="ml-auto w-fit max-w-[80%] rounded-2xl rounded-br-md bg-primary px-4 py-2 text-[14px] text-on-primary">{m.text}</p>;
  if (m.role === "system")
    return (
      <p className="flex items-center justify-center gap-1.5 text-[12px] text-faint">
        <CalendarCheck className="size-3.5" aria-hidden />
        {m.text}
      </p>
    );
  return (
    <div className="w-fit max-w-[85%] rounded-2xl rounded-bl-md bg-surface-3 px-4 py-3 text-[14px]">
      <p className="font-semibold">{m.text}</p>
      {m.list && m.list.length > 0 && (
        <ul className="mt-2 space-y-1">
          {m.list.map((x, i) => {
            const row = (
              <>
                <span className="font-medium">{x.title}</span>
                <span className="num text-muted">{x.when}</span>
                <span className="text-faint">{x.sub}</span>
              </>
            );
            return (
              <li key={`${i}-${x.title}`}>
                {x.href ? (
                  <Link href={x.href} className="flex gap-3 rounded hover:underline">
                    {row}
                  </Link>
                ) : (
                  <span className="flex gap-3">{row}</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {m.link && (
        <Link href={m.link.href} className="mt-2 inline-flex items-center gap-1 font-semibold text-primary hover:underline">
          {m.link.label}
          <ArrowRight className="size-3.5" aria-hidden />
        </Link>
      )}
    </div>
  );
}

const CATEGORY_KEYS: CategoryKey[] = ["personal", "study", "team", "etc"];
const CARD_TITLE: Record<ChatPreview["kind"], string> = { create: "이렇게 등록할까요?", update: "이렇게 바꿀까요?", delete: "이 일정을 삭제할까요?" };
const DONE_LABEL: Record<ChatPreview["kind"], string> = { create: "등록함", update: "바꿈", delete: "삭제함" };

/** 읽기 전용 일시 — 종일은 end(exclusive) 하루 전까지, 시각은 같은 날이면 끝 시각만 */
function fmtWhen(start: string, end: string, allDay: boolean): string {
  const s = parseLocal(start);
  if (allDay) {
    const last = end ? addDays(parseLocal(end), -1) : s;
    return last > s ? `${fmtDateTime(s, false)} ~ ${fmtDateTime(last, false)}` : fmtDateTime(s, false);
  }
  if (!end) return fmtDateTime(s);
  const e = parseLocal(end);
  return start.slice(0, 10) === end.slice(0, 10) ? `${fmtDateTime(s)}~${fmtTime(e)}` : `${fmtDateTime(s)} ~ ${fmtDateTime(e)}`;
}

/** 'YYYY-MM-DD' ± n일 */
const shiftDate = (d: string, n: number) => toDateStr(addDays(parseLocal(d), n));

/** 시각 일정의 끝 — 시작 날짜 + 고른 시각. 시작 시각 이하이면 다음 날로 넘긴다(자정 넘김) */
function endAt(start: string, time: string): string {
  const day = start.slice(0, 10);
  return time <= start.slice(11, 16) ? `${shiftDate(day, 1)}T${time}` : `${day}T${time}`;
}

/** 미리보기 카드 — 확인 전에는 아무것도 바뀌지 않는다. 고친 값은 확인할 때 서버로 같이 보낸다 */
function PreviewCard({
  m,
  categories,
  onConfirm,
  onCancel,
}: {
  m: ChatPreview;
  categories: Record<CategoryKey, CategoryInfo>;
  onConfirm: (id: string, edits?: PreviewEdits) => Promise<void>;
  onCancel: (id: string) => Promise<void>;
}) {
  const [title, setTitle] = useState(m.title);
  const [start, setStart] = useState(m.start);
  // 종일이면 화면에는 끝 날짜를 포함(inclusive)으로 — 서버 값(exclusive) 하루 전, 시작보다 앞서면 시작으로
  const [end, setEnd] = useState(() => {
    if (!m.allDay) return m.end;
    const last = m.end ? shiftDate(m.end, -1) : m.start;
    return last < m.start ? m.start : last;
  });
  const [category, setCategory] = useState<CategoryKey>(m.category);
  const [saving, setSaving] = useState(false);
  const allDay = m.allDay;
  const done = m.state !== "pending";
  const off = done || saving;
  const isDelete = m.kind === "delete";
  const labelOf = (k: string) => categories[k as CategoryKey]?.label ?? k;

  const run = async (fn: () => Promise<void>) => {
    if (saving) return;
    setSaving(true);
    try {
      await fn();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={`w-full max-w-[460px] rounded-2xl border-2 bg-surface p-4 ${done ? "border-border opacity-70" : "border-primary"}`}>
      <p className="mb-3 flex flex-wrap items-center gap-2 text-[14px] font-bold">
        {CARD_TITLE[m.kind]}
        {m.state === "confirmed" && <Chip tone="ok">{DONE_LABEL[m.kind]}</Chip>}
        {m.state === "canceled" && <Chip>취소함</Chip>}
        {m.state === "expired" && <Chip tone="warn">만료됨 — 다시 말씀해 주세요</Chip>}
      </p>
      {m.kind === "update" && m.before && (
        <p className="mb-3 text-[13px] text-muted">
          <span className="text-faint">바꾸기 전 </span>
          <span className="line-through">
            {m.before.title} · {fmtWhen(m.before.start, m.before.end, m.before.allDay)} · {labelOf(m.before.category)}
          </span>
        </p>
      )}
      {isDelete ? (
        <dl className="grid grid-cols-[48px_1fr] gap-x-3 gap-y-2 text-[14px]">
          <dt className="text-muted">제목</dt>
          <dd className="font-medium">{m.title}</dd>
          <dt className="text-muted">일시</dt>
          <dd className="num">{fmtWhen(m.start, m.end, m.allDay)}</dd>
          <dt className="text-muted">분류</dt>
          <dd>{m.categoryLabel || labelOf(m.category)}</dd>
        </dl>
      ) : (
        <dl className="grid grid-cols-[48px_1fr] gap-x-3 gap-y-2 text-[14px]">
          <dt className="text-muted">제목</dt>
          <dd>
            <input className="field field-sm" value={title} onChange={(e) => setTitle(e.target.value)} disabled={off} aria-label="제목" />
          </dd>
          <dt className="text-muted">일시</dt>
          <dd className="flex flex-wrap gap-1">
            {allDay ? (
              <>
                <input
                  type="date"
                  className="field field-sm w-auto"
                  value={start}
                  onChange={(e) => {
                    const v = e.target.value;
                    setStart(v);
                    if (v) setEnd((x) => (x < v ? v : x));
                  }}
                  disabled={off}
                  aria-label="시작"
                />
                <input
                  type="date"
                  className="field field-sm w-auto"
                  value={end}
                  min={start}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (v) setEnd(v < start ? start : v);
                  }}
                  disabled={off}
                  aria-label="끝 (포함)"
                />
              </>
            ) : (
              <>
                <input
                  type="datetime-local"
                  className="field field-sm w-auto"
                  value={start}
                  onChange={(e) => {
                    const v = e.target.value;
                    setStart(v);
                    // 끝은 시각만 고치므로 날짜는 시작 날짜를 따른다 (시작 시각 이하이면 다음 날)
                    if (v) setEnd((x) => endAt(v, x.slice(11, 16)));
                  }}
                  disabled={off}
                  aria-label="시작"
                />
                <span className="flex flex-col">
                  <input
                    type="time"
                    className="field field-sm w-auto"
                    value={end.slice(11, 16)}
                    onChange={(e) => {
                      const v = e.target.value;
                      if (v) setEnd(endAt(start, v));
                    }}
                    disabled={off}
                    aria-label="끝"
                    aria-describedby={end.slice(0, 10) !== start.slice(0, 10) ? `${m.id}-end-day` : undefined}
                  />
                  {end.slice(0, 10) !== start.slice(0, 10) && (
                    <span id={`${m.id}-end-day`} className="mt-0.5 text-[12px] text-faint">
                      끝 {fmtDateTime(parseLocal(end), false)}
                    </span>
                  )}
                </span>
              </>
            )}
          </dd>
          <dt className="text-muted">분류</dt>
          <dd>
            <select className="field field-sm w-auto" value={category} onChange={(e) => setCategory(e.target.value as CategoryKey)} disabled={off} aria-label="분류">
              {CATEGORY_KEYS.map((k) => (
                <option key={k} value={k}>
                  {labelOf(k)}
                </option>
              ))}
            </select>
          </dd>
        </dl>
      )}
      {m.conflict && !done && (
        <Banner tone="warn" className="mt-3" icon={<TriangleAlert aria-hidden />}>
          {m.conflict}
        </Banner>
      )}
      {m.warning && !done && (
        <Banner tone="warn" className="mt-3" icon={<TriangleAlert aria-hidden />}>
          {m.warning}
        </Banner>
      )}
      {!done && (
        <div className="mt-3 flex justify-end gap-2">
          <button type="button" className="btn btn-sm" disabled={saving} onClick={() => run(() => onCancel(m.id))}>
            취소
          </button>
          <button
            type="button"
            className={`btn btn-sm ${isDelete ? "btn-danger" : "btn-primary"}`}
            disabled={saving || (!isDelete && !title.trim())}
            onClick={() => run(() => onConfirm(m.id, isDelete ? undefined : { title: title.trim(), start, end: allDay ? shiftDate(end, 1) : end, allDay, category }))}
          >
            {isDelete ? "삭제" : "확인"}
          </button>
        </div>
      )}
    </div>
  );
}
