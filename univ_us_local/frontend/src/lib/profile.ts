// C2 사용자 프로필 — GET /api/profile 이 주는 모양 (C2_Profile_agent/student/service.py get() 과 짝).
// 요구사항정의서 C2 4절. 이름·학번 항목은 없다(C2-D5).

export type Track = "single" | "double" | "minor";
export const TRACK_LABEL: Record<Track, string> = { single: "단일전공", double: "복수전공", minor: "부전공" };

export const ENROLLMENT = ["재학", "휴학", "졸업유예", "수료"] as const;
export type Enrollment = (typeof ENROLLMENT)[number];

// 학자금 지원구간 0~10 (한국장학재단). 모르면 비워 둔다.
export const INCOME_BRACKETS = Array.from({ length: 11 }, (_, i) => i);
export const REGIONS = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"] as const;
export const FLAG_LABEL: Record<string, string> = {
  disability: "장애",
  veteranFamily: "국가보훈 대상",
  multiChild: "다자녀 가정",
  singleParent: "한부모 가정",
  basicLivelihood: "기초생활수급·차상위",
};

/** F12 관심사 — 태그(대외활동 화면의 태그 사전) · 자유 키워드 · 제외 키워드 (요구사항정의서 F12-R10~R13) */
export interface Interests {
  tags: string[];
  keywords: string[];
  exclude: string[];
}

export interface Gpa {
  value: number;
  scale: number; // 4.5 · 4.3 · 4.0 — 임의 환산하지 않는다
  basis: string;
}

export interface ProfileFields {
  collegeCode: string | null;
  deptCode: string | null;
  majorCode: string | null;
  college: string | null;
  department: string | null;
  major: string | null;
  deptPath: string | null; // 'AI융합대학 › 인공지능학부 › 인공지능전공'
  affiliationRetired: boolean; // 선택기가 기본으로 숨기는 예전 줄(개편·폐지 · 같은 이름의 옛 조직) — 저장된 값은 그대로 읽힌다
  admissionYear: number | null;
  track: Track | null;
  grade: number | null;
  enrollmentStatus: Enrollment | null;
  semestersCompleted: number | null;
  gpa: Gpa | null;
  lastSemesterGpa: Gpa | null;
  earnedCredits: number | null;
  lastSemesterCredits: number | null;
  incomeBracket: number | null;
  residenceRegion: string | null;
  highSchoolRegion: string | null;
  flags: Record<string, boolean> | null;
  interests: Interests | string[] | null; // F12 관심사 {tags, keywords, exclude} — 예전 값은 글자 목록일 수 있다
  // draftContext(신청서 초안 재료)는 2026-11-19 초안 폐기로 C2 에서 뺐다
}

export interface ProfileDoc {
  exists: boolean;
  profile: ProfileFields;
  filledBy: Record<string, "auto" | "user">; // 학사시스템에서 자동 / 내가 입력
  edited: string[]; // 자동으로 채운 값을 내가 고친 항목 → '수정함'
  complete: boolean; // 필수(학과·입학년도·이수유형) 입력됨
  missing: string[];
  onboardingSkipped: boolean;
  updatedAt: string | null;
  importedAt: string | null;
  changed?: string[];
}

type Editable = Omit<ProfileFields, "collegeCode" | "deptCode" | "majorCode" | "college" | "department" | "major" | "deptPath" | "affiliationRetired">;

/** PATCH /api/profile — 보낸 항목만 저장, null 이면 지운다 */
export type ProfilePatch = { [K in keyof Editable]?: Editable[K] | null } & {
  affiliation?: { deptCode: string; majorCode: string | null } | null;
  onboardingSkipped?: boolean;
};

/** 선택기 줄의 상태 — 교육과정검색은 지금까지 있었던 코드를 모두 주므로 서버가 가려 준다 (요구사항정의서 C2-R12)
 *  current 지금 신입생을 받는 곳 · past 최근 10년 안에 받았던 곳(재학생이 고른다) · old 그 밖(기본으로 숨긴다) */
export type DeptStatus = "current" | "past" | "old";

/** 학과 선택기의 한 줄 (GET /api/master/departments) */
export interface DeptEntry {
  code: string; // 고르는 줄의 키 = 전공 코드 또는 학과 코드
  collegeCode: string;
  college: string;
  deptCode: string;
  department: string;
  majorCode: string | null;
  major: string | null;
  path: string;
  status: DeptStatus;
  until: number | null; // 마지막으로 신입생을 받은 학년도 (past · old 에서 알 때)
  why: "gone" | "dup" | "org" | "closed" | "none" | null; // old 인 이유 — 목록에서 사라짐 · 같은 이름의 옛 코드 · 학생 소속 아님 · 오래전에 모집 끝 · 모집 기록 없음
  retired: boolean; // status === "old"
  upcoming: boolean; // 새로 생긴 곳(다음 학년도 신설) — 아직 별표1·교육과정이 없다
  note?: string | null; // '전공 배정 전'
}

export interface MasterSummary {
  updatedAt: string | null;
  year: number | null;
  source: "bundled" | "local" | "none";
  colleges: number;
  count: number; // 고를 수 있는 줄 (current + past)
  current: number;
  hidden: number; // 기본으로 숨기는 옛 줄
  total: number;
  checkedAt: string | null; // 줄 상태를 실측한 날
  checkedYear: number | null; // 그 실측이 본 마지막 입학년도
}

export interface JobState {
  running: boolean;
  startedAt: string | null;
  finishedAt: string | null;
  ok: boolean | null;
  error: string | null;
  needLogin: boolean;
  alreadyRunning?: boolean;
}

export interface ImportState extends JobState {
  result: {
    found: string[]; // 학사시스템에서 읽은 항목
    changed: string[];
    skipped: string[]; // 내가 입력한 값이라 덮지 않음
    invalid: string[];
    affiliationFound: string | null;
    importedAt: string;
  } | null;
}

export const FIELD_LABEL: Record<string, string> = {
  deptCode: "소속",
  admissionYear: "입학년도",
  track: "이수유형",
  grade: "학년",
  enrollmentStatus: "학적",
  semestersCompleted: "이수 학기",
  gpa: "평점",
  earnedCredits: "취득 학점",
  lastSemesterCredits: "직전 학기 학점",
};

export const fmtGpa = (g: Gpa | null) => (g ? `${g.value.toFixed(2)} / ${g.scale}` : null);
