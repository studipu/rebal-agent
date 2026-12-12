import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { OrderEmail } from "../lib/OrderEmail";

describe("OrderEmail", () => {
  it("renders the generated mail table without changing codes, quantities or surrounding text", () => {
    render(<OrderEmail text={"안녕하세요.\n\n구분 | 종목코드 | 수량\n---|---|---\n매도 | 011470 | 2,001\n\n합계: 420,210,000원\n승인 전 발송 금지."} />);
    const table = screen.getByRole("table", { name: "메일 주문 내역" });
    expect(within(table).getByRole("cell", { name: "011470" })).toBeInTheDocument();
    expect(within(table).getByRole("cell", { name: "2,001" })).toBeInTheDocument();
    expect(within(table).getAllByRole("row")).toHaveLength(2);
    expect(screen.getByText(/합계: 420,210,000원/)).toHaveTextContent("승인 전 발송 금지.");
  });

  it("keeps ordinary pipes as text and never interprets HTML", () => {
    const { container } = render(<OrderEmail text={'문장 | 그대로\n\n| 종목 | 수량 |\n| --- | ---: |\n| <img src=x onerror=alert(1)> | 10 |'} />);
    expect(screen.getByText("문장 | 그대로")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "<img src=x onerror=alert(1)>" })).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });
});
