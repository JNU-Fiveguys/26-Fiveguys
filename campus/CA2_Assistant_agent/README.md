# CA2_Assistant_agent — 캠퍼스 생활 Q&A + 에이전트 대화

담당: AI·데이터 2 · 정의서: [CA2](../docs/캠퍼스에이전트_기능정의서_CA1_CA2.md#ca2--캠퍼스-생활-qa--에이전트-대화)

유니버스 PC 앱의 대화창에서 전남대 캠퍼스 생활을 물어볼 수 있습니다. “백도 좌석은 어떤 앱으로 예약해?”라고 물으면 API 키 없이도 학교 안내와 출처 카드를 찾습니다. 모델을 연결하면 질문에 필요한 문단을 고르고, 앱이 그 문단과 출처를 함께 보여 줍니다. 당일 학식은 학교 주간식단으로, 백도의 빈자리는 모바일도서관 앱으로 안내합니다.

## 모듈 계획

| 모듈 | 하는 일 | 정의서 |
|---|---|---|
| `kb` | 문서 · FAQ 등록, 조각내기(300~800자), 메타(캠퍼스 · 카테고리 · 검증일 · 출처 · 부서) | 4-마 · 6절 · 8절 |
| `search` | 하이브리드 검색(키워드 BM25 + 임베딩) → 역순위 합(RRF) 상위 8개, 캠퍼스 필터 | 4-나 · 6절 |
| `answer` | 근거 조각만으로 답하기 · 출처 카드 · 모르면 담당 부서 안내 · 오래된 문서 경고 | 4-나 |
| `agent` | Function Calling 도구 고르기 · 도구 호출 상한 · 미리보기 쓰기(알림 예약) · 범위 밖(학사) 안내 | 4-다 · 4-라 · 5절 |
| `eval` | Q&A 100 · 거절 40 · 도구 선택 50 평가셋과 채점 스크립트 | 13절 |
| `api` | `/v1/agent/chat`(SSE) · `/v1/kb/search` · `/v1/agent/feedback` · 관리자 API | 9절 |

## 지키는 선

- **대화는 계산하지 않는다** — 시간 · 순위 · 메뉴는 도구 결과만 말한다(WE-Meet 요구사항정의서 F9 와 같은 원칙).
- 학사 질문(휴학 · 수강 · 졸업 · 성적 · 장학)에는 답하지 않고 유니버스 PC 앱으로 안내한다.
- robots 규칙이 막은 학교 사이트는 자동 수집하지 않는다 — 문서는 사람이 모아 출처 URL · 검증일과 함께 등록한다.
- 서버는 대화 원문을 저장하지 않는다(평가 로그는 옵트인 · 익명 · 30일).

## 처음 할 일

1. FAQ 질문 목록(생활관 · 도서관 · 편의시설 · 학생증 · 보건 · 교통 …)
2. 지식 원천 정리 — 바로 쓸 수 있는 것 / 기관 허락이 필요한 것
3. 모델 후보 비교표(한국어 품질 · 함수 호출 · 비용 · 속도)

## 프로토타입 (2026-11-14 — 이 PC 에서만 도는 1차 버전)

폰 앱·캠퍼스 서버 없이 **내 PC 에서만** 도는 형태로 먼저 만든다. 사용자가 자기 AI API 키를 넣으면 바로 대화가 켜지고, 키가 없으면 간단 모드(저장된 자료 검색)로 돈다.

```bash
# 저장소 루트에서 (개발 venv: desktop/sidecar/.venv — fastapi · uvicorn · keyring)
cd campus/CA2_Assistant_agent
../../desktop/sidecar/.venv/bin/python -m assistant          # → http://127.0.0.1:8765
../../desktop/sidecar/.venv/bin/python -m pytest tests -q    # 외부 접속 없이 가짜 LLM 서버로 시험
```

| 파일 | 하는 일 |
|---|---|
| `assistant/settings.py` | AI 연결 설정 — 제공자 목록 · 주소 · 모델은 `data/settings.json`, **키는 OS 암호 저장소(keyring)에만**. 주소를 바꾸면 예전 키를 버린다 |
| `assistant/llm.py` | OpenAI 호환 호출 — 대화 · 스트리밍 · 도구 호출 조립 · 모델 목록 · 연결 시험 |
| `assistant/kb.py` · `search.py` | `knowledge/*.json` 을 조각내 키워드(BM25) 검색 — 캠퍼스 필터 · 근거 문턱 · 오래된 문서 표시 |
| `assistant/agent.py` | 도구 고르기(등록 방식) · 한 턴 상한 · 알림 미리보기 · LLM 없을 때 간단 모드 |
| `assistant/grounding.py` | 복수 시설별 공개 근거 선택 · 후속 질문의 시설·캠퍼스·시간대 연결 · 위기 연락처 안내 |
| `assistant/pdfsearch.py` | 강의자료 PDF 를 쪽별 글자로 읽어(캐시) 질문과 맞는 쪽만 고른다 — 출처 '파일 p.N'. 쪽수 상한을 넘으면 답하지 않는다 |
| `assistant/privacy.py` | 학번·주민등록번호·비밀번호처럼 보이면 보내기 전에 묻기 |
| `assistant/api.py` · `web/index.html` | 로컬 API(127.0.0.1 전용) + 시험용 화면 |

**정의서와 다르게 한 것 (프로토타입)**
- 서버·폰 앱 없이 로컬 서버 하나. 키는 서버가 아니라 사용자 PC 의 암호 저장소에 둔다(사용자가 자기 키를 넣는다).
- 검색은 키워드(BM25)만 — 임베딩·하이브리드(D3)는 아직 없다. 형태소 분석기 대신 글자 2개 묶음을 쓴다.
- 도구는 `search_campus_info` · `create_reminder`(미리보기까지만, 실제 알림 발송 없음) 둘. 식사·학식·날씨·오늘 맥락 도구는 없다.
- 대화 기록은 화면 메모리에 둔다. 공개 생활 질문의 검색 순위와 자료 밖 질문의 오답 수는 `python tests/eval/benchmark.py --details`로 확인할 수 있다. 피드백·관리자 화면은 후속 작업이다.
- [캠퍼스 생활 자료 목록](knowledge/README.md)에서 용봉캠퍼스의 학식·교통·도서관·학생 지원 등 주제별 안내와 전남대 공통 에듀롬 자료를 찾을 수 있다. 대화는 `search_campus_info`로 이를 검색하고, AI 연결 전에도 간단 모드에서 답과 출처 카드를 보여 준다.
- **유니버스 PC 앱에 붙으면 '내 데이터로 답하기'가 된다(2026-11-14 팀 합의).** 학사 백엔드(`univ_us_local/backend/app/assistant.py`)가 이 폴더의
  `agent.tool` 로 내 일정·과제·시험·출결·졸업 학점·강의자료 도구를 등록하고 `agent.set_role` 로 역할을 바꾼다. 성적은 넘기지 않는다.
  이 폴더는 학사 코드를 import 하지 않는다(방향은 학사 → CA2 뿐). 정의서의 '학사 질문은 답하지 않는다'(CA2-R30)와 달라진 점이다.
- 강의자료 본문은 사용자가 **동의한 뒤에만** AI 로 보낸다(`settings.consent`, 학사 요구사항 F4-R40). 내 PC 모델(Ollama)이면 동의 없이도 밖으로 나가지 않는다.
- `.env` 의 `LLM_MAIN_*` 도 여전히 읽는다(개발용). 화면에서 저장한 설정이 먼저다.

## OpenAI 연결 방식

- `https://api.openai.com/v1`은 모델명 분기 없이 `/responses`를 공통으로 사용한다. 설정에서 Responses API의 텍스트·함수 호출 지원 모델을 선택한다. `/models` 목록에 나온다고 모든 모델이 대화·도구 호출을 지원하는 것은 아니다.
- `temperature`와 `reasoning.effort`는 보내지 않고 모델 기본값을 사용한다. `max_output_tokens`는 추론과 출력의 합계 상한이며, `CA2_OPENAI_MAX_OUTPUT_TOKENS`로 설정한다(기본 4096, 연결 시험에도 적용). 직접 `max_tokens` 인자를 전달한 호출은 그 상한을 그대로 따른다. 실제 생성량에 따라 과금되며, 모델에 따라 추론 시간과 사용량은 달라진다.
- 함수 정의·실행 결과·스트리밍 응답을 기존 에이전트 인터페이스로 변환한다. 응답 완료를 확인한 뒤에만 도구를 실행하며, 실패·중단·토큰 상한 도달·빈 응답은 오류로 처리한다.
- `store: false`로 요청하고, 도구 실행에 필요한 출력 항목(암호화된 추론 상태·phase·call ID)은 같은 턴의 메모리에서만 이어 보낸다. UI나 로컬 대화 기록에는 넣지 않는다. API 키는 기존 OS 암호 저장소를 사용한다.
- 학교 TimelyAI의 OpenAI 전용 주소 `https://hello.timelyai.io/api/v2/chat/direct/openai`에는 `/chat/completions`로 요청한다. 연결 시험과 대화 모두 `max_completion_tokens`에 같은 출력 상한을 적용하고 모델 기본 온도를 사용한다.
- Gemini·Ollama·K-EXAONE과 그 밖의 사용자 지정 주소는 기존 `/chat/completions` 형식과 옵션을 사용한다. 사용자가 선택한 모델로 연결한다.
- 회귀 테스트는 실제 키 없이 로컬 가짜 HTTP 서버로 연결 시험·스트리밍·도구 실행 왕복·중단 처리를 검증한다. 실제 모델별 연결과 응답 품질은 별도 확인이 필요하다.

참고: [Responses 마이그레이션](https://developers.openai.com/api/docs/guides/migrate-to-responses), [추론 모델의 출력 토큰 상한](https://developers.openai.com/api/docs/guides/reasoning).
