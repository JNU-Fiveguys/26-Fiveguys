"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDownAZ,
  BookOpen,
  Clock,
  Download,
  ExternalLink,
  FileText,
  LayoutDashboard,
  Lock,
  RefreshCw,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import { Page, PageHeader } from "@/components/ui/Layout";
import { Tabs } from "@/components/ui/Tabs";
import { Banner, EmptyState, ErrorPanel, SkeletonList } from "@/components/ui/Feedback";
import { Chip, StatusBadge } from "@/components/ui/Chip";
import { Modal } from "@/components/ui/Modal";
import { useAppData } from "@/components/app/AppData";
import { api } from "@/lib/api";
import { fmtMD, parseLocal } from "@/lib/dates";
import { useStored } from "@/lib/storage";
import { useMaterials } from "@/lib/useMaterials";
import {
  KIND_FILTERS,
  KIND_TONE,
  pagesText,
  sizeText,
  sortMaterials,
  STATE_TONE,
  timeText,
  timeTitle,
  type MaterialItem,
  type MaterialKind,
  type MaterialSort,
} from "@/lib/materials";
import { closeQuery, navigateQuery, useQueryValue } from "@/lib/useQueryState";

// /courses — 과목 목록, /courses?course=<id> — 그 과목의 강의자료 (Frontend-Route 9절).
//
// F4 는 e클래스에서 F6 가 받아 둔 강의자료·게시판 첨부·과제 첨부를 과목별로 모아 보여 주고, 앱 안에서 열거나
// 내려받는 것이 전부다(F4-R01·R02·R04·R07·R08·R50~R52 · S01·S02·S05). 요약·예상 문제·질문(RAG)은 2026-11-28 정의에서
// 폐기 — 탭·첫 사용 동의·예시 데이터를 같이 걷어냈다.
// 과목 화면의 `←` 는 과목 목록으로, 대시보드는 오른쪽 위 버튼으로 간다 (2026-11-28 사용자 요청).

export default function CoursesPage() {
  const courseId = useQueryValue("course");
  return (
    <Page>
      {courseId ? <CourseDetail id={courseId} /> : <CourseList />}
      <SourceViewer />
    </Page>
  );
}

/* ---------------------------------------------------------------- 과목 목록 (F4-S01) */

function CourseList() {
  const { syncing, startSync } = useAppData();
  const { data, loading, error, busy, reload, rescan } = useMaterials();
  const courses = data?.courses ?? [];
  const withFiles = courses.filter((c) => c.files > 0);

  return (
    <>
      <PageHeader
        icon={<BookOpen />}
        title="강의자료"
        subtitle={
          data
            ? `${data.totals.files}개 자료 · ${data.totals.pages}쪽 · ${data.totals.courses}과목`
            : "과목을 고르면 자료를 보고 열어 볼 수 있습니다"
        }
        actions={
          <>
            <button type="button" className="btn btn-sm" onClick={() => rescan()} disabled={busy}>
              <RefreshCw aria-hidden />
              다시 훑기
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => void startSync()} disabled={syncing}>
              <Download aria-hidden />
              {syncing ? "가져오는 중…" : "e클래스에서 가져오기"}
            </button>
          </>
        }
      />
      {error ? (
        <ErrorPanel message={`자료 목록을 불러오지 못했습니다 — ${error}`} onRetry={() => void reload()} />
      ) : loading ? (
        <SkeletonList rows={4} />
      ) : (
        <>
          {data && !data.source.eclass.available && (
            <Banner tone="warn" className="mb-4">
              아직 e클래스에서 자료를 받은 적이 없습니다 — <b>e클래스에서 가져오기</b>를 한 번 눌러 주세요.
            </Banner>
          )}
          {withFiles.length === 0 ? (
            <EmptyState
              icon={<BookOpen />}
              title="강의자료가 없습니다"
              action={
                <>
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => void startSync()} disabled={syncing}>
                    e클래스 동기화
                  </button>
                  <Link href="/settings/sources" className="btn btn-sm">
                    수집 원천 설정
                  </Link>
                </>
              }
            >
              e클래스 동기화를 하면 과목별 강의자료·첨부파일이 여기 모입니다
            </EmptyState>
          ) : (
            <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {courses.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    onClick={() => navigateQuery({ course: c.id }, "push")}
                    className="card card-hover flex h-full w-full flex-col gap-3 p-4 text-left hover:bg-surface-2"
                  >
                    <span className="flex items-center gap-2">
                      <span className="size-2.5 flex-none rounded-full" style={{ background: c.color ?? "var(--faint)" }} aria-hidden />
                      <span className="truncate text-[15px] font-bold">{c.short}</span>
                      <span className="ml-auto text-[12px] text-faint">{c.code}</span>
                    </span>
                    <span className="flex flex-wrap items-center gap-2 text-[13px] text-muted">
                      <FileText className="size-4" aria-hidden />
                      자료 <b className="num text-text">{c.files}</b>
                      {c.pages > 0 && <span className="num text-faint">· {c.pages}쪽</span>}
                      {c.attention > 0 && (
                        <Chip tone="warn" square>
                          확인 {c.attention}
                        </Chip>
                      )}
                      {c.uploads > 0 && (
                        <Chip tone="study" square>
                          직접 {c.uploads}
                        </Chip>
                      )}
                      {c.lastUploadedAt && (
                        <span className="num ml-auto text-[12px] text-faint" title="이 과목에 가장 최근 올라온 자료">
                          최근 {fmtMD(parseLocal(c.lastUploadedAt))}
                        </span>
                      )}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </>
  );
}

/* ---------------------------------------------------------------- 과목 화면 (F4-S02) */

function CourseDetail({ id }: { id: string }) {
  const { courses } = useAppData();
  const m = useMaterials(id);
  const mine = m.data?.courses.find((c) => c.id === id);
  const course = courses.find((c) => c.id === id);
  const title = mine?.short || course?.short || "과목";

  return (
    <>
      <PageHeader
        // `←` 는 과목 목록으로 — 목록에서 push 로 들어왔으면 뒤로가기, 주소로 바로 들어왔으면 course 를 지운다.
        // 예전 탭 주소(?tab=summary 등)가 남아 있어도 같이 지운다.
        back={{ label: "과목 목록", onClick: () => closeQuery(["course", "tab"]) }}
        icon={<BookOpen />}
        title={title}
        subtitle={mine ? `${mine.files}개 자료 · ${mine.pages}쪽${mine.code ? ` · ${mine.code}` : ""}` : course?.code}
        actions={
          <Link href="/" className="btn btn-sm">
            <LayoutDashboard aria-hidden />
            대시보드
          </Link>
        }
      />
      <MaterialList courseId={id} m={m} />
    </>
  );
}

/* ---------------------------------------------------------------- 자료 목록 (F4-S02 · R50·R51) */

const SORT_ITEMS: { key: MaterialSort; label: string; hint: string; icon: typeof Clock }[] = [
  { key: "time", label: "시간순", hint: "e클래스에 올라온 순서 — 먼저 올라온 자료가 위", icon: Clock },
  { key: "name", label: "이름순", hint: "파일 이름순 — 숫자는 크기대로(2강 → 10강)", icon: ArrowDownAZ },
];

function MaterialList({ courseId, m }: { courseId: string; m: ReturnType<typeof useMaterials> }) {
  const { syncing, startSync } = useAppData();
  const [kind, setKind] = useState<MaterialKind | "all">("all");
  // 보기(시간순·이름순)는 이 PC 에 기억한다 — 처음은 시간순 (F4-R51). 과목마다가 아니라 한 가지 설정이다.
  const [savedSort, setSort] = useStored<MaterialSort>("courses-sort", "time");
  const sort: MaterialSort = savedSort === "name" ? "name" : "time";
  const [q, setQ] = useState("");
  const [over, setOver] = useState(false);
  const course = m.data?.courses.find((c) => c.id === courseId);
  const files = useMemo(() => m.data?.materials ?? [], [m.data]);

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const picked = files.filter(
      (f) =>
        (kind === "all" || f.kind === kind) &&
        (!needle || f.title.toLowerCase().includes(needle) || f.activity.toLowerCase().includes(needle) || f.post.toLowerCase().includes(needle)),
    );
    return sortMaterials(picked, sort);
  }, [files, kind, q, sort]);

  if (m.error) return <ErrorPanel message={`자료를 불러오지 못했습니다 — ${m.error}`} onRetry={() => void m.reload()} />;
  if (m.loading) return <SkeletonList rows={5} />;

  const drop = (fs: FileList | null) => {
    setOver(false);
    if (fs && fs.length) void m.upload(fs);
  };

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        drop(e.dataTransfer.files);
      }}
      className={`rounded-xl transition-colors ${over ? "bg-primary-soft ring-2 ring-primary" : ""}`}
    >
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Tabs
          variant="pill"
          size="sm"
          label="자료 종류"
          value={kind}
          onChange={setKind}
          items={KIND_FILTERS.map((f) => ({
            key: f.key,
            label: f.label,
            count: f.key === "all" ? files.length : (course?.byKind[f.key as MaterialKind] ?? 0),
          }))}
        />
        <Tabs
          variant="pill"
          size="sm"
          label="정렬"
          value={sort}
          onChange={setSort}
          items={SORT_ITEMS.map(({ key, label, hint, icon: Icon }) => ({
            key,
            label: (
              <span className="inline-flex items-center gap-1" title={hint}>
                <Icon className="size-3.5" aria-hidden />
                {label}
              </span>
            ),
          }))}
        />
        <label className="relative ml-auto">
          <span className="sr-only">자료 검색</span>
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-faint" aria-hidden />
          <input className="field field-sm w-44 pl-8" placeholder="파일 이름" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <button type="button" className="btn btn-sm" onClick={() => void m.rescan()} disabled={m.busy} title="수집 폴더를 다시 훑습니다">
          <RefreshCw aria-hidden />
          다시 훑기
        </button>
        <label className="btn btn-primary btn-sm cursor-pointer">
          <Upload aria-hidden />
          파일 추가
          <input
            type="file"
            multiple
            className="sr-only"
            disabled={m.busy}
            onChange={(e) => {
              drop(e.target.files);
              e.target.value = "";
            }}
          />
        </label>
      </div>

      {files.length === 0 ? (
        <EmptyState
          icon={<FileText />}
          title="이 과목의 강의자료가 없습니다"
          action={
            <button type="button" className="btn btn-primary btn-sm" onClick={() => void startSync()} disabled={syncing}>
              e클래스 동기화
            </button>
          }
        >
          e클래스 동기화로 자료를 받아오거나, 파일을 이 영역에 끌어다 놓아 직접 추가하세요
        </EmptyState>
      ) : shown.length === 0 ? (
        <EmptyState compact icon={<Search />} title="조건에 맞는 자료가 없습니다" />
      ) : (
        <ul className="overflow-hidden rounded-xl border border-border bg-surface">
          {shown.map((f) => (
            <MaterialRow key={f.id} m={f} onDelete={() => void m.remove(f)} busy={m.busy} />
          ))}
        </ul>
      )}

      <p className="hint mt-3 text-center">
        파일을 이 영역에 끌어다 놓아도 추가됩니다 (최대 {m.data?.limits.maxFileMB ?? 100}MB · 문서 파일만)
      </p>
      {m.data && (
        <p className="hint mt-1 text-center">
          보관함: <code className="text-faint">{m.data.source.libraryDir}</code> — e클래스에서 받은 자료를 여기로 들여옵니다
          {m.data.source.eclass.manifestAt && ` · 마지막 수집 ${m.data.source.eclass.manifestAt.replace("T", " ").slice(0, 16)}`}
        </p>
      )}
    </div>
  );
}

// 손쓸 것이 있는 상태(파일 없음·암호)만 경고색, 나머지(중복·내려감·보관 실패 사유)는 안내로만
const ALERT_NOTE = new Set<MaterialItem["state"]>(["missing", "locked"]);

function MaterialRow({ m, onDelete, busy }: { m: MaterialItem; onDelete: () => void; busy: boolean }) {
  const [confirm, setConfirm] = useState(false);
  const origin = m.post || m.activity;
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-4 py-3 last:border-b-0">
      <FileText className="size-5 flex-none text-faint" aria-hidden />
      <button
        type="button"
        className="min-w-0 flex-1 text-left"
        onClick={() => navigateQuery({ file: m.id }, "push")}
        title={m.viewable ? "앱 안에서 열기" : "이 형식은 내려받아서 봅니다"}
      >
        <span className="block truncate text-[14px] font-semibold hover:text-primary">{m.title}</span>
        <span className="block truncate text-[12px] text-faint">
          {/* 시간 정보 — 예전 '주차(추정)' 자리 (F4-R50) */}
          <span className="num font-medium text-muted" title={timeTitle(m)}>
            {timeText(m)}
          </span>
          {` · ${pagesText(m)} · ${sizeText(m)} · ${m.kindLabel}`}
          {origin ? ` · ${origin}` : ""}
        </span>
      </button>
      <Chip tone={KIND_TONE[m.kind]} square className="hidden sm:inline-flex">
        {m.kindLabel}
      </Chip>
      {m.state !== "ok" && <StatusBadge tone={STATE_TONE[m.state]}>{m.stateLabel}</StatusBadge>}
      <span className="flex flex-none items-center gap-1">
        <a
          className="btn btn-ghost btn-icon btn-sm"
          href={m.downloadUrl}
          download={m.title}
          aria-label={`${m.title} 내려받기`}
          title="내려받기"
        >
          <Download aria-hidden />
        </a>
        {m.eclassUrl && (
          <a
            className="btn btn-ghost btn-icon btn-sm"
            href={m.eclassUrl}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`${m.title} e클래스에서 보기`}
            title="e클래스에서 보기"
          >
            <ExternalLink aria-hidden />
          </a>
        )}
        {m.canDelete ? (
          <button
            type="button"
            className={`btn btn-icon btn-sm ${confirm ? "btn-danger" : "btn-ghost"}`}
            disabled={busy}
            aria-label={confirm ? `${m.title} 정말 삭제` : `${m.title} 삭제`}
            title={confirm ? "한 번 더 누르면 지웁니다" : "삭제"}
            onClick={() => (confirm ? onDelete() : setConfirm(true))}
            onBlur={() => setConfirm(false)}
          >
            <Trash2 aria-hidden />
          </button>
        ) : (
          <span className="grid size-8 place-items-center" title="e클래스 수집분은 원본이 그쪽이라 지울 수 없습니다">
            <Lock className="size-3.5 text-faint" aria-label="삭제 잠김" />
          </span>
        )}
      </span>
      {m.note && <p className={`w-full pl-8 text-[12px] ${ALERT_NOTE.has(m.state) ? "text-warn-text" : "text-faint"}`}>{m.note}</p>}
    </li>
  );
}

/* ---------------------------------------------------------------- 원문 뷰어 (F4-R52 · S05) */

/** `?file=` (push) — PDF·텍스트는 앱 안에서, 나머지(hwp·pptx …)는 내려받기 안내. 뒤로가기·ESC 로 닫힌다. */
function SourceViewer() {
  const fileId = useQueryValue("file");
  const [m, setM] = useState<MaterialItem | null>(null);
  const [error, setError] = useState<string | null>(null);
  const asked = useRef<string | null>(null);

  useEffect(() => {
    if (!fileId || asked.current === fileId) return;
    asked.current = fileId;
    setM(null);
    setError(null);
    api
      .material(fileId)
      .then(setM)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [fileId]);

  useEffect(() => {
    if (!fileId) asked.current = null;
  }, [fileId]);

  return (
    <Modal
      open={!!fileId}
      onClose={() => closeQuery(["file", "page"])}
      size="xl"
      title={m ? m.title : "원문"}
      footer={
        m && (
          <>
            <span className="num mr-auto text-[12px] text-faint" title={timeTitle(m)}>
              {timeText(m)} · {pagesText(m)} · {sizeText(m)}
            </span>
            {m.eclassUrl && (
              <a className="btn" href={m.eclassUrl} target="_blank" rel="noopener noreferrer">
                <ExternalLink aria-hidden />
                e클래스에서 보기
              </a>
            )}
            <a className="btn btn-primary" href={m.downloadUrl} download={m.title}>
              <Download aria-hidden />
              내려받기
            </a>
          </>
        )
      }
    >
      {error ? (
        <div className="grid place-items-center rounded-lg border border-border bg-surface-2 p-8 text-center text-[14px] text-muted">
          <div>
            <FileText className="mx-auto mb-2 size-8 text-faint" aria-hidden />
            원문을 열지 못했습니다 — {error}
          </div>
        </div>
      ) : !m ? (
        <div className="skeleton h-[60vh] w-full rounded-lg" aria-busy="true" />
      ) : m.viewable ? (
        <iframe src={m.fileUrl} title={m.title} className="h-[70vh] max-h-[70vh] w-full rounded-lg border border-border bg-surface-2" />
      ) : (
        <div className="grid place-items-center rounded-lg border border-border bg-surface-2 p-10 text-center text-[14px] text-muted">
          <div>
            <FileText className="mx-auto mb-2 size-8 text-faint" aria-hidden />
            <b className="text-text">{m.ext}</b> 는 앱 안에서 바로 열 수 없습니다 — 내려받아서 보세요.
            <p className="mt-1 text-[13px]">
              {pagesText(m)} · {sizeText(m)}
            </p>
          </div>
        </div>
      )}
    </Modal>
  );
}
