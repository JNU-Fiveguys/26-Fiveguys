// F4 강의자료 — /api/materials 가 주는 모양 (F4_Textbook_agent/textbook/service.py 의 view·overview 와 1:1).
// F4 는 **e클래스 자료를 저절로 모아 보관하고, 앱 안에서 열어 보고 내려받는 것**이 전부다.
// 요약·예상 문제·질문(RAG)은 2026-11-28 정의에서 폐기했다 — 그 자리(분석 상태·동의·예시 데이터)도 같이 걷어냈다.

import type { Tone } from "@/components/ui/Chip";
import { fmtDateTime, parseLocal } from "./dates";

export type MaterialKind = "lecture" | "board" | "assignment" | "upload";
/** ok 이상 없음(배지 없음) · missing 파일 없음 · detached e클래스에서 내려감 · locked 암호 · duplicate 중복 */
export type MaterialState = "ok" | "missing" | "detached" | "locked" | "duplicate";
/** 시간 정보의 근거 — uploaded e클래스에 올라온 시각 · added 직접 추가한 시각 · collected 올라온 시각을 몰라 받은 시각 */
export type MaterialTimeBasis = "uploaded" | "added" | "collected";

export interface MaterialItem {
  id: string; // mt:<해시12>
  courseId: string;
  course: string;
  title: string;
  source: "eclass" | "upload";
  kind: MaterialKind;
  kindLabel: string;
  activity: string; // e클래스 활동·게시판 이름
  post: string; // 게시판 글 제목 (첨부일 때)
  ext: string;
  pages: number | null;
  size: number;
  sizeMB: number;
  uploadedAt: string | null; // e클래스에 올라온 시각 — 파일 Last-Modified, 없으면 게시글 작성일
  uploadedFrom: "file" | "post" | null;
  timeAt: string | null; // 시간순의 기준이자 화면에 보이는 시각 (uploadedAt → 직접 추가면 addedAt → 받은 시각)
  timeBasis: MaterialTimeBasis;
  stored: "link" | "copy" | "upload" | "eclass" | ""; // F4 보관함에 어떻게 들여왔나 (eclass = 못 들여와 F6 자리를 가리킴)
  detached: boolean; // e클래스 목록에서는 내려갔지만 보관본이 남아 있다 — 이때만 지울 수 있다
  state: MaterialState;
  stateLabel: string; // ok 면 빈 문자열
  note: string;
  textState: "text" | "none" | "unknown";
  dupOf: string | null;
  missing: boolean;
  viewable: boolean; // 앱 안에서 바로 열리는 형식인가 (아니면 내려받기만)
  canDelete: boolean; // 직접 추가분과 '내려간 보관본'만 true (e클래스에 아직 있는 자료는 원본이 그쪽)
  eclassUrl: string;
  fileUrl: string;
  downloadUrl: string;
  addedAt: string;
  collectedAt: string | null;
}

export interface MaterialDetail extends MaterialItem {
  path: string; // 보관함 안의 실제 경로
  originPath: string; // 어디서 들여왔나 (F6 수집 폴더)
  sameActivity: { id: string; title: string }[];
  dupWith?: { id: string; title: string } | null;
}

export interface MaterialCourse {
  id: string;
  name: string;
  short: string;
  code: string;
  section: string;
  color: string | null;
  files: number;
  pages: number;
  byKind: Record<MaterialKind, number>;
  states: Partial<Record<MaterialState, number>>;
  uploads: number;
  attention: number; // 확인 필요 — 파일 없음·암호 (중복·내려감은 안내만, 세지 않는다)
  lastCollectedAt: string | null;
  lastUploadedAt: string | null; // 이 과목에 가장 최근 올라온 자료의 시각
}

export interface MaterialTotals {
  files: number;
  pages: number;
  sizeMB: number;
  courses: number;
  byKind: Record<MaterialKind, number>;
  states: Partial<Record<MaterialState, number>>;
  uploads: number;
  attention: number;
  stored: Partial<Record<"link" | "copy" | "upload" | "eclass", number>>;
  detached: number;
}

export interface MaterialScan {
  skipped?: boolean;
  files: number;
  new: number;
  changed: number;
  removed: number;
  missing: number;
  placed: number;
  detached: number;
  reread: number;
  duplicates: number;
  elapsedMs: number;
  updatedAt: string | null;
}

export interface MaterialsOverview {
  updatedAt: string | null;
  scannedAt: string | null;
  scan: MaterialScan | null;
  source: {
    eclass: { available: boolean; dataDir: string; manifestAt: string | null; note: string };
    libraryDir: string; // 자료가 실제로 보관되는 곳 (F4_Textbook_agent/data/materials)
    uploadDir: string;
  };
  limits: { maxFileMB: number; allowedExt: string[] };
  totals: MaterialTotals;
  courses: MaterialCourse[];
  materials: MaterialItem[]; // 서버는 시간순(올라온 순서)으로 준다
  filter: { course: string | null; kind: MaterialKind | null; q: string };
}

/** /api/status 의 materials 칸 (기능 타일) */
export interface MaterialsStatus {
  available: boolean;
  error?: string;
  updatedAt?: string | null;
  scannedAt?: string | null;
  files?: number;
  pages?: number;
  courses?: number;
  uploads?: number;
  attention?: number;
  eclassAvailable?: boolean;
}

/** 상태 색 — 색만으로 구분하지 않는다(라벨은 서버가 stateLabel 로 준다). ok 는 배지를 그리지 않는다 */
export const STATE_TONE: Record<MaterialState, Tone> = {
  ok: "neutral",
  missing: "danger",
  locked: "warn",
  detached: "neutral",
  duplicate: "neutral",
};

export const KIND_TONE: Record<MaterialKind, Tone> = {
  lecture: "primary",
  board: "info",
  assignment: "accent",
  upload: "study",
};

export const KIND_FILTERS: { key: MaterialKind | "all"; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "lecture", label: "강의자료" },
  { key: "board", label: "게시판 첨부" },
  { key: "assignment", label: "과제 첨부" },
  { key: "upload", label: "직접 추가" },
];

export const sizeText = (m: { sizeMB: number; size: number }) =>
  m.size < 1024 * 1024 ? `${Math.max(1, Math.round(m.size / 1024))}KB` : `${m.sizeMB}MB`;

export const pagesText = (m: { pages: number | null; ext: string }) =>
  m.pages ? `${m.pages}${m.ext === ".pptx" || m.ext === ".ppt" ? "장" : "쪽"}` : "—";

/* ---------------------------------------------------------------- 보기: 시간순 · 이름순 (F4-R51, 2026-11-28) */

/** time = 올라온 순서(먼저 올라온 것이 위, 기본) · name = 이름순 */
export type MaterialSort = "time" | "name";
export const MATERIAL_SORTS = ["time", "name"] as const satisfies readonly MaterialSort[];

// 이름 안의 숫자는 숫자로 비교한다 — '2강' < '10강', 'Week 2_2' < 'Week10'
const collator = new Intl.Collator("ko", { numeric: true, sensitivity: "base" });
const stem = (title: string) => title.replace(/\.[^.\s]{1,8}$/, "");

/** 이름순 — 확장자를 뺀 이름을 먼저 비교한다. 그래야 '8강 서브모듈.pdf' 가 '8강 서브모듈_업데이트.pdf' 보다 앞이다
 *  (확장자까지 비교하면 '_' 가 '.' 보다 앞이라 업데이트본이 먼저 온다). 서버 tie-break(service.natural_key)와 같은 규칙. */
export const compareNames = (a: string, b: string) => collator.compare(stem(a), stem(b)) || collator.compare(a, b);

/** 시간순 — timeAt 오름차순, 시각이 같으면(한 글에 여러 파일) 이름순, 시각을 모르면 맨 아래 */
function byTime(a: MaterialItem, b: MaterialItem): number {
  if (a.timeAt !== b.timeAt) {
    if (!a.timeAt) return 1;
    if (!b.timeAt) return -1;
    return a.timeAt < b.timeAt ? -1 : 1;
  }
  return compareNames(a.title, b.title);
}

export function sortMaterials(list: MaterialItem[], sort: MaterialSort): MaterialItem[] {
  return [...list].sort(sort === "name" ? (a, b) => compareNames(a.title, b.title) || byTime(a, b) : byTime);
}

/* ---------------------------------------------------------------- 시간 정보 (예전 '주차(추정)' 자리) */

const TIME_WORD: Record<MaterialTimeBasis, string> = { uploaded: "", added: "추가", collected: "받음" };

/** 자료 줄의 시각 — '9월 3일 (수) 13:21'. 올해가 아니면 연도를 붙이고, e클래스 시각이 아니면 '추가'·'받음'을 붙인다 */
export function timeText(m: Pick<MaterialItem, "timeAt" | "timeBasis">, now = new Date()): string {
  if (!m.timeAt) return "시각 모름";
  const d = parseLocal(m.timeAt);
  if (isNaN(d.getTime())) return m.timeAt;
  const base = `${d.getFullYear() !== now.getFullYear() ? `${d.getFullYear()}년 ` : ""}${fmtDateTime(d)}`;
  const word = TIME_WORD[m.timeBasis];
  return word ? `${base} ${word}` : base;
}

/** 시각에 마우스를 올렸을 때 — 그 시각이 무엇인지 */
export function timeTitle(m: Pick<MaterialItem, "timeBasis" | "uploadedFrom">): string {
  if (m.timeBasis === "added") return "직접 추가한 시각";
  if (m.timeBasis === "collected") return "e클래스에 올라온 시각을 몰라 받은 시각을 적었습니다";
  return m.uploadedFrom === "post" ? "e클래스에 올라온 시각 (게시글 작성 시각)" : "e클래스에 올라온 시각";
}
