export type AgentRole = "explorer" | "a11y" | "security" | "fixer";
export type Severity = "critical" | "high" | "medium" | "low";
export type IssueCategory = "security" | "accessibility";

export interface AuditIssue {
  id: string;
  category: IssueCategory;
  severity: Severity;
  title: string;
  description: string;
  element: string;
  before_code: string;
  after_code: string;
}

export interface StatusEvent {
  type: "status";
  agent: AgentRole;
  message: string;
  timestamp?: string;
}

export interface IssueEvent {
  type: "issue";
  data: AuditIssue;
}

export interface DoneEvent {
  type: "done";
  status?: "completed" | "failed";
  error?: string | null;
  security_score: number;
  a11y_score: number;
  screenshot_url?: string;
}

export type AuditEvent = StatusEvent | IssueEvent | DoneEvent;
