// F2 졸업요건 — GET /api/graduation/status 가 주는 모양 (F2_Graduation_agent/graduation/calc.py · service.py 와 짝).
// 요구사항정의서 F2 6절 `GraduationStatus`. 계산은 백엔드 규칙 코드 한 곳에서만 한다 — 이 파일에 계산 규칙을 두지 않는다.

import type { Gpa, JobState, Track } from "./profile";

export type Verdict = "충족" | "부족" | "확인 필요";
export type RulesetLevel = "user" | "exact" | "dept" | "approx" | "nearest" | "track" | "none";
export type CertState = "done" | "todo" | "unknown";

export interface CourseBrief {
  id: string;
  name: string;
  code: string | null;
  credits: number;
  grade: string | null;
  year: number | null;
  semester: string | null;
  source: "hakstd" | "manual";
}

export interface RequiredCourse {
  code: string | null;
  name: string;
  credits: number;
  grade?: number | null; // 권장 학년
  term?: string | null;
  done?: boolean;
}

export interface GradArea {
  key: string;
  label: string;
  group: "ge" | "major" | "free" | ""; // 교양 · 전공 · 일반선택
  derived: boolean; // 직접 분류되는 과목이 없는 영역(전공심화) — 앞 영역의 초과분으로만 찬다
  required: number;
  own: number; // 이 영역으로 분류된 학점
  earned: number; // 초과 이월까지 반영한 학점
  outflow: number;
  inflow: number;
  overflowTo: string | null;
  short: number;
  courses: CourseBrief[];
  requiredCourses: RequiredCourse[];
  missingCourses: RequiredCourse[];
  coursesSource: "curriculum" | "ruleset" | null;
  coursesApprox: boolean; // 내 입학년도 교육과정이 없어 가장 가까운 해의 목록
  listExceeds: boolean; // 목록의 학점 합이 기준보다 많다 — 그중 골라 듣는 학과
  listUnknown: boolean; // 교육과정을 아직 받지 않아 과목 목록을 모름
  ok: boolean;
  evidence: string;
}

export interface GradCheck {
  key: string;
  label: string;
  required: number;
  earned: number;
  short: number;
  state: "ok" | "short" | "unknown";
  approximate: boolean;
  seriesUnknown: boolean; // 계열(인문사회·예체능 / 이공)에 따라 필요한 조건인데 내 계열을 모른다
  known: boolean; // 교양영역 칸을 읽었는지
  courses: CourseBrief[];
  evidence: string;
  common: string | null;
}

export interface GradCert {
  key: string;
  label: string;
  detail: string;
  required: boolean;
  state: CertState;
  memo: string;
  updatedAt: string | null;
  evidence: string;
  hintFound: string[]; // 이수 과목에서 찾은 관련 과목 (예: 생활영어1) — 체크는 사용자가
}

export interface GradCourseRow {
  id: string;
  year: number | null;
  semester: string | null; // 1 · 2 · 여름 · 겨울
  code: string | null;
  name: string;
  credits: number;
  grade: string | null;
  rawCategory: string | null; // 학사시스템 교과구분 원문
  geArea: string | null; // 교양영역
  status: string | null;
  retake: string | null;
  source: "hakstd" | "manual";
  memo: string | null;
  area: string | null; // null = 미분류
  areaSetBy: "user" | "map" | "none";
  excluded: boolean;
  excludedReason: string | null;
  excludedByUser: boolean;
  keepByUser: boolean; // 자동으로 빠진 과목(재수강·성적 없음)을 '넣기'로 살렸다
  areaOverride: string | null;
}

export interface RulesetSource {
  docName?: string;
  url?: string;
  related?: { docName: string; url: string }[];
  checkedAt?: string | null;
}

export interface RulesetMeta {
  id: string | null;
  label: string; // '2023 입학 · 소프트웨어전공 기준' (공학교육인증 과정이면 ' · 공학교육인증' 이 붙는다)
  level: RulesetLevel;
  levelLabel: string;
  warnings: string[];
  edited: boolean;
  baseChanged: boolean;
  verified: boolean;
  track: Track;
  trackLabel: string;
  totalCredits: number | null;
  areas: { key: string; label: string; derived: boolean }[];
  base: { id: string; version: number; label: string } | null; // 지금 자동으로 붙는 공식 기준 (내 수정본을 쓰는 중에도)
  variants: { key: string; label: string }[]; // 같은 전공에 과정이 둘(일반 / 공학교육인증)인 학과만
  variant: string;
  geCap: { min: number | null; max: number | null; evidence: string } | null; // 교양 인정 상한
  series: "humanities" | "science" | "arts" | null; // 계열 (교양 계열 의무)
  tableRow: Record<string, number> | null; // 교학규정 별표1 의 그 줄
  notes: string[];
  source: RulesetSource | null;
  commonSources: (RulesetSource & { id: string })[];
  curriculum: { sources: { code: string; year: number; origin: string; url?: string }[]; missing: string[]; year: number | null } | null;
  totalEvidence: string;
  minGpaEvidence: string;
}

export interface GraduationStatus {
  verdict: Verdict;
  reasons: { doubts: string[]; shorts: string[]; unknowns: string[]; notes: string[] };
  total: {
    required: number | null;
    earned: number;
    short: number | null;
    remaining: number | null;
    areaShort: number;
    geEarned: number; // 교양으로 분류된 학점
    geCap: number | null; // 교양 인정 상한
    geOver: number; // 상한을 넘어 졸업학점에 넣지 않은 교양 학점
  };
  gpa: { required: { value: number; scale: number } | null; current: Gpa | null; ok: boolean | null; note: string };
  areas: GradArea[];
  checks: GradCheck[];
  certifications: GradCert[];
  unmapped: CourseBrief[];
  courses: GradCourseRow[];
  headline: string;
  computedAt: string;
  ruleset: RulesetMeta;
  profile: { department: string | null; major: string | null; admissionYear: number | null; track: Track | null; deptCode: string | null; majorCode: string | null };
  profileMissing: string[];
  data: { importedAt: string | null; hakstdCount: number; manualCount: number; count: number };
  updatedAt: string | null;
}

/** /api/status 의 graduation 칸 — 기능 타일 */
export interface GraduationSummary {
  available: boolean;
  error?: string;
  updatedAt?: string | null;
  verdict?: Verdict;
  remaining?: number | null;
  earned?: number;
  required?: number | null;
  headline?: string;
  level?: RulesetLevel;
  hasData?: boolean;
  unmapped?: number;
  profileMissing?: string[];
  importedAt?: string | null;
  import?: GradImportState;
  curriculum?: { running: boolean }; // 교육과정을 뒤에서 받는 중
}

export interface GradImportState extends JobState {
  result: {
    count: number;
    added: number;
    removed: number;
    importedAt: string;
    empty?: boolean; // 학사시스템에 아직 이수한 과목이 없다 (첫 학기) — 실패가 아니다
    skipped?: number;
    profile: { changed?: string[]; skipped?: string[] } | null;
  } | null;
}

export interface CurriculumState {
  codes: string[];
  year: number | null; // 받을 교육과정 학년도 (2020 이전 입학은 가장 가까운 2021)
  admissionYear?: number | null;
  have: string[];
  missing: string[];
  collegeCode: string | null;
  sync: JobState & { result: { year: number; codes: { code: string; count: number }[]; empty: string[] } | null };
}

export interface CourseInput {
  name: string;
  credits: number;
  year?: number | null;
  semester?: string | null;
  grade?: string | null;
  code?: string | null;
  area?: string | null;
  memo?: string;
}

export interface CoursePatch extends Partial<CourseInput> {
  applyToCategory?: boolean;
  excluded?: boolean;
  keep?: boolean; // 자동 제외 풀기 ('넣기')
}

export interface Assumptions {
  areas: Record<string, number>;
  courses: string[];
}

export interface SimSide {
  verdict: Verdict;
  total: GraduationStatus["total"];
  headline: string;
  areas: { key: string; label: string; required: number; earned: number; short: number; ok: boolean; missing: string[] }[];
}

export interface Plan {
  id: string;
  name: string;
  track: Track;
  assumptions: Assumptions;
  createdAt: string;
}

/* ---------------------------------------------------------------- 룰셋 (/settings/requirements) */

export interface RulesetArea {
  key: string;
  label: string;
  group?: "ge" | "major" | "free" | "";
  derived?: boolean;
  minCredits: number;
  overflowTo?: string;
  coursesFrom?: string; // 교과구분 — 교육과정검색에서 과목 목록을 채운다
  courses?: RequiredCourse[];
  coursesSource?: "curriculum" | "ruleset";
  evidence: string;
}

export interface RulesetCert {
  key: string;
  label: string;
  detail: string;
  required: boolean;
  evidence: string;
  hintCourses?: string[];
}

export interface RulesetDoc {
  id: string | null;
  university?: string;
  college?: string | null;
  deptCode?: string | null;
  department?: string | null;
  majorCode?: string | null;
  major?: string | null;
  admissionYear?: number | null;
  admissionYearTo?: number | null;
  tableYear?: number | null; // 교학규정 별표1 의 어느 해 표에서 왔는지
  track?: Track;
  variant?: string | null;
  geCap?: { min: number | null; max: number | null; evidence: string } | null;
  skipCommon?: boolean; // 대학 공통 교양 영역 조건을 붙이지 않는다 (편입학자)
  totalCredits: number | null;
  totalEvidence: string;
  minGpa: { value: number; scale: number } | null;
  minGpaEvidence: string;
  areas: RulesetArea[];
  checks: { key: string; label: string; minCredits: number; match: string[]; evidence: string; common?: string; approximate?: boolean }[];
  certifications: RulesetCert[];
  categoryMap: Record<string, string>;
  notes: string[];
  source: RulesetSource | null;
  version?: number;
  verified?: boolean;
  curriculum?: RulesetMeta["curriculum"];
  commonSources?: RulesetMeta["commonSources"];
}

export interface RulesetListItem {
  id: string;
  department: string | null;
  major: string | null;
  admissionYear: number;
  admissionYearTo: number | null;
  track: Track;
  totalCredits: number | null;
  label: string;
}

export interface RulesetView {
  target: { deptCode: string | null; majorCode: string | null; admissionYear: number | null; track: Track; label: string };
  level: RulesetLevel;
  levelLabel: string;
  warnings: string[];
  edited: boolean;
  editedAt: string | null;
  base: { id: string; version: number; label: string } | null;
  baseChanged: boolean;
  ruleset: RulesetDoc | null; // 펼친 것(과목 목록·공통 조건 포함) — 보기용
  editable: RulesetDoc; // 편집용 원본 (없으면 빈 템플릿)
  isTemplate: boolean;
  similar: RulesetListItem[];
  categoryMapMine: Record<string, string>;
  variants: { key: string; label: string }[];
  variant: string;
  label: string;
}

export interface CategoryView {
  rows: { raw: string; base: string | null; mine: string | null; area: string | null; courses: number }[];
  areas: { key: string; label: string }[];
}

/* ---------------------------------------------------------------- 표시 도우미 */

export const VERDICT_TONE: Record<Verdict, "ok" | "accent" | "warn"> = { 충족: "ok", 부족: "accent", "확인 필요": "warn" };

export const LEVEL_TONE: Record<RulesetLevel, "ok" | "primary" | "warn" | "neutral"> = {
  user: "primary",
  exact: "ok",
  dept: "ok",
  approx: "warn",
  nearest: "warn",
  track: "warn",
  none: "neutral",
};

export const CERT_LABEL: Record<CertState, string> = { done: "충족", todo: "미충족", unknown: "모름" };

/** 3 → '3', 2.5 → '2.5' */
export const num = (n: number | null | undefined) => (n === null || n === undefined ? "—" : Number.isInteger(n) ? String(n) : n.toFixed(1));

/** '2024-1' · '2024-여름' 을 학기 순서대로 */
const SEM_ORDER: Record<string, number> = { "1": 1, 여름: 2, "2": 3, 겨울: 4 };
export const termKey = (c: { year: number | null; semester: string | null }) => `${c.year ?? 0}-${c.semester ?? ""}`;
export const termSort = (a: string, b: string) => {
  const [ya, sa] = a.split("-");
  const [yb, sb] = b.split("-");
  return Number(ya) - Number(yb) || (SEM_ORDER[sa] ?? 9) - (SEM_ORDER[sb] ?? 9);
};
export const termLabel = (k: string) => {
  const [y, s] = k.split("-");
  if (y === "0") return "학기 미상";
  return s === "여름" || s === "겨울" ? `${y}년 ${s}계절` : `${y}년 ${s}학기`;
};

export const SEMESTER_OPTIONS = [
  { value: "1", label: "1학기" },
  { value: "여름", label: "여름 계절" },
  { value: "2", label: "2학기" },
  { value: "겨울", label: "겨울 계절" },
];
