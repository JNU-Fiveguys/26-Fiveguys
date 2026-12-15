import type { Metadata } from "next";
import { Suspense } from "react";
import CampusChatPage from "@/components/pages/CampusChatPage";

// 캠퍼스 대화(CA2) — 학사 대화(/chat · F9)와 따로 쓰는 화면이다.
export const metadata: Metadata = { title: "캠퍼스 대화 · 유니버스" };

export default function Page() {
  return (
    <Suspense>
      <CampusChatPage />
    </Suspense>
  );
}
