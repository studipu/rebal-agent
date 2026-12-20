/* 서버 응답 타입. 손으로 쓰지 않고 OpenAPI 에서 자동 생성한 schema.d.ts 에서 꺼내 쓴다.
   (서버 응답 모양이 바뀌면 `npm run gen:api` 로 다시 만들면 타입 검사가 어긋난 곳을 알려 준다.) */
import type { components } from "./schema";

type S = components["schemas"];

export type User = S["UserOut"];
export type Me = S["MeOut"];
export type LoginOut = S["LoginOut"];
export type AuthMode = S["AuthModeOut"];
export type RunItem = S["RunItem"];
export type RunPage = S["RunPage"];
export type RunDetail = S["RunDetail"];
export type Step = S["StepOut"];
export type Job = S["JobOut"];
export type Recovery = S["RecoveryOut"];
export type CanDecide = S["CanDecide"];
export type RunAccepted = S["RunAccepted"];
export type RunRequest = S["RunRequest"];
export type Funds = S["FundsOut"];
export type Audit = S["AuditOut"];
export type Status = S["StatusOut"];
export type DecisionOut = S["DecisionOut"];
export type ExportOut = S["ExportOut"];
export type Token = S["TokenOut"];
export type TokenCreated = S["TokenCreated"];
export type Problem = S["ProblemOut"];

export type FundSummary = S["FundSummary"];
export type OffTarget = S["OffTarget"];
export type Approval = S["ApprovalOut"];
export type AuditRecord = S["AuditRecord"];
export type PersonRef = S["PersonRef"];
export type Artifact = S["ArtifactOut"];

export type OrderRow = S["OrderRow"];             // 주문 한 줄. CSV 값이라 숫자도 모두 문자열
export type ComplianceOut = S["ComplianceOut"];
export type ValidationOut = S["ValidationOut"];
export type RuleResult = S["RuleResult"];         // 점검 한 줄 (severity 는 한도 규칙에만)
export type ApprovalEvent = S["ApprovalEventOut"];
export type DraftMeta = S["DraftMeta"];
export type AnalysisSummary = S["AnalysisSummary"];
export type DisclosureFund = S["DisclosureFund"];
export type DisclosureReviewItem = S["DisclosureReviewItem"];
export type RecoveryStats = S["RecoveryStats"];
export type IngestStatus = S["IngestStatus"];
export type CompanyInfo = S["CompanyInfo"];
export type StockDisclosures = S["StockDisclosures"];
export type DisclosureDocument = S["DisclosureDocumentOut"];
export type DocumentBlock = S["DocumentBlock"];
export type DisclosureSummary = S["DisclosureSummaryOut"];
export type SummaryEvidence = S["SummaryEvidence"];
export type DisclosureContext = S["DisclosureContext"];
