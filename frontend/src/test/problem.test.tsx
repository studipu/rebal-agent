// problem+json 오류: 서버가 준 detail 을 그대로 보여 준다 (없으면 title). 401 이면 로그인 처리 함수를 부른다
import { screen } from "@testing-library/react";
import { api, ApiError, setUnauthorizedHandler } from "../api/client";
import { Inbox } from "../pages/Inbox";
import { json, mockFetch, problem, renderApp } from "./utils";

test("api(): detail 을 오류 문장으로, 상태 코드를 함께 준다", async () => {
  mockFetch({ "GET /api/v1/runs/X": () => problem(403, "열람자 역할은 이 일을 할 수 없습니다.") });
  const err = await api("/runs/X").catch((e: unknown) => e);
  expect(err).toBeInstanceOf(ApiError);
  expect((err as ApiError).message).toBe("열람자 역할은 이 일을 할 수 없습니다.");
  expect((err as ApiError).status).toBe(403);
});

test("api(): detail 이 없으면 title", async () => {
  mockFetch({ "GET /api/v1/x": () => json(500, { title: "Internal Server Error", status: 500 }, "application/problem+json") });
  await expect(api("/x")).rejects.toThrow("Internal Server Error");
});

test("api(): 401 이면 로그인 화면으로 보내는 함수를 부른다", async () => {
  const onUnauth = vi.fn();
  setUnauthorizedHandler(onUnauth);
  mockFetch({ "GET /api/v1/runs": () => problem(401, "로그인이 필요합니다.") });
  await expect(api("/runs")).rejects.toThrow("로그인이 필요합니다.");
  expect(onUnauth).toHaveBeenCalled();
  setUnauthorizedHandler(null);
});

test("화면: 목록을 못 받으면 서버 문장을 오류 상자에 보여 준다", async () => {
  mockFetch({ "GET /api/v1/runs?limit=50": () => problem(503, "데이터베이스에 연결하지 못했습니다.") });
  renderApp(<Inbox />);
  expect(await screen.findByRole("alert")).toHaveTextContent("데이터베이스에 연결하지 못했습니다.");
});

test("화면: 서버 문자열은 HTML 로 해석되지 않고 글자로 보인다", async () => {
  mockFetch({ "GET /api/v1/runs?limit=50": () => problem(400, "<img src=x onerror=alert(1)>") });
  renderApp(<Inbox />);
  const box = await screen.findByRole("alert");
  expect(box).toHaveTextContent("<img src=x onerror=alert(1)>");
  expect(box.querySelector("img")).toBeNull();
});
