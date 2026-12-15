"use client";

import { useState } from "react";
import { Page } from "@/components/ui/Layout";
import { Tabs } from "@/components/ui/Tabs";
import AcademicChat from "@/components/chat/AcademicChat";
import CampusChat from "@/components/chat/CampusChat";
import { navigateQuery, useQueryParam } from "@/lib/useQueryState";

// /chat — 대화. 두 대화를 한 화면에서 탭으로 고른다 (?mode= · 탭이라 replace, Frontend-Route 19절).
//   학사   (F9  · components/chat/AcademicChat) 내 일정·과제·시험·출결·졸업 학점을 묻고 말로 일정을 등록한다.
//                 이 PC 안에서 도는 내장 모델이 답한다 — 내 학사 정보가 밖으로 나가지 않는다.
//   캠퍼스 (CA2 · components/chat/CampusChat)   식당·시설·교통·학생 지원 같은 캠퍼스 생활을 묻는다.
//                 모델 연결 전에는 공개 안내를 검색하고, 'AI 연결 설정'을 하면 고른 모델로 대화한다.
// 대시보드 대화 카드(/chat?q=…)는 학사 탭으로 온다 — 카드의 예시가 일정 등록·마감 조회라서다.
// 캠퍼스 대화 기록은 화면(메모리)에만 있다. 그래서 한 번 연 탭은 지우지 않고 숨겨만 둔다 — 탭을 오가도 하던 대화가 남는다.

type Mode = "academic" | "campus";
const MODES: readonly Mode[] = ["academic", "campus"];
const HINT: Record<Mode, string> = {
  academic: "내 일정·과제·시험·출결·졸업 학점을 묻고, 말로 일정을 등록합니다. 이 PC 안에서 도는 모델이 답합니다.",
  campus: "식당·시설·교통·학생 지원 같은 캠퍼스 생활을 묻습니다. 공개 안내를 검색하고, ‘AI 연결 설정’을 하면 연결한 모델이 답합니다.",
};

export default function ChatPage() {
  const [mode] = useQueryParam<Mode>("mode", "academic", MODES);
  // 지금까지 연 탭 — 렌더 중에 덧붙인다(이전 렌더 값에서 이어지는 상태라 effect 를 쓰지 않는다)
  const [opened, setOpened] = useState<Mode[]>([mode]);
  if (!opened.includes(mode)) setOpened([...opened, mode]);

  // ?q= 는 처음 열린 탭이 한 번 보낸다. 탭을 바꿀 때 지워서, 나중에 열리는 탭이 같은 질문을 또 보내지 않게 한다.
  const pick = (m: Mode) => navigateQuery({ mode: m === "academic" ? null : m, q: null });

  const tabs = (
    <div className="mb-4">
      <Tabs
        label="대화 종류"
        value={mode}
        onChange={pick}
        items={[
          { key: "academic", label: "학사" },
          { key: "campus", label: "캠퍼스" },
        ]}
      />
      <p className="mt-2 text-[13px] text-muted">{HINT[mode]}</p>
    </div>
  );

  return (
    <Page>
      <div hidden={mode !== "academic"}>{opened.includes("academic") && <AcademicChat modeTabs={tabs} />}</div>
      <div hidden={mode !== "campus"}>{opened.includes("campus") && <CampusChat modeTabs={tabs} />}</div>
    </Page>
  );
}
