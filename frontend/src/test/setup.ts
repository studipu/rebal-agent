// 시험(테스트) 준비: 화면 검사 도우미(toBeInTheDocument 등)를 켜고, 시험마다 화면을 비운다.
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => cleanup());
