// The screens' data from the Python API (apps/api). Same functions and types as src/data/api.ts, which
// computes them from sample data for the tests and the demo. The app uses this module (vite.config.ts
// points "@/data/api" here); `remote.test.ts` checks that every data function is replaced here and
// gives the same results as the sample on the same records, so sample data never mixes with real data.
//
// Pure helpers (propertyLabel, describeFee, propertyLine, CheckError) come from helpers.ts, the types from api.ts.
import type {
  Channel,
  Customer,
  FormContext,
  FormTemplate,
  ID,
  ManagementAgreement,
  OutgoingMessage,
  Property,
} from "@/domain/types";
import type { Locale } from "@/i18n";
import type { AgreementRecord, Check } from "./checks";
import { clean, get, patch, post, put, request, ApiDetailError } from "./http";
import type * as Sample from "./api";
import { CheckError, InUseError, type UsedBy } from "./helpers";
import { DocumentError, type DocumentProblem, type FileText } from "./documents";

// Types from the sample module, helpers from helpers.ts: nothing here loads the sample data, so the
// built app does not contain it.
export type * from "./api";
export * from "./helpers";

type Row<T> = Promise<T>;
const read = async <T>(p: Promise<unknown>): Row<T> => clean<T>(await p);

// ---------- customers, properties, tenants ----------

export const listCustomers = (): Row<Sample.CustomerRow[]> => read(get("/customers"));
export const getCustomer = (id: ID): Row<Sample.CustomerDetail> => read(get(`/customers/${id}`));
export const listProperties = (): Row<Sample.PropertyRow[]> => read(get("/properties"));
export const getProperty = (id: ID): Row<Sample.PropertyDetail> => read(get(`/properties/${id}`));
export const listTenants = (): Row<Sample.TenantRow[]> => read(get("/tenants"));
export const getTenant = (id: ID): Row<Sample.TenantDetail> => read(get(`/tenants/${id}`));

/** The full ID number: the API checks the role and writes the reveal to the audit log. */
/** Deletes a record made by mistake; one still in use gives an InUseError saying by what. */
async function remove(path: string): Promise<void> {
  try {
    await request("DELETE", path);
  } catch (e) {
    if (e instanceof ApiDetailError && e.code === "in_use") throw new InUseError((e.detail as { used_by: UsedBy[] }).used_by);
    throw e;
  }
}
export const deleteCustomer = (id: ID) => remove(`/customers/${id}`);
export const deleteProperty = (id: ID) => remove(`/properties/${id}`);
export const deleteTenant = (id: ID) => remove(`/tenants/${id}`);
export const deleteLease = (id: ID) => remove(`/leases/${id}`);
export const deleteAgreement = (id: ID) => remove(`/agreements/${id}`);

export async function revealCustomerTaxId(id: ID): Promise<string | undefined> {
  const r = await post<{ taxId: string | null }>(`/customers/${id}/reveal-tax-id`);
  return r.taxId ?? undefined;
}

// ---------- issues and professionals ----------

export const listIssues = (f: Sample.IssueFilter = {}): Row<Sample.IssueRow[]> =>
  read(get("/issues", { status: f.status, urgency: f.urgency, customer_id: f.customerId, property_id: f.propertyId, q: f.q }));
export const getIssue = (id: ID): Row<Sample.IssueDetail> => read(get(`/issues/${id}`));
export const listProfessionals = (f: Sample.ProfessionalFilter = {}): Row<Sample.ProfessionalRow[]> =>
  read(get("/professionals", { trade: f.trade, city: f.city, q: f.q }));
export const listCities = (): Row<string[]> => read(get("/cities"));
export const getProfessional = (id: ID): Row<Sample.ProfessionalDetail> => read(get(`/professionals/${id}`));
export const professionalOptions = (issueId: ID): Row<Sample.ProfessionalOption[]> => read(get(`/issues/${issueId}/professional-options`));
export const listServiceAreas = (): Row<Sample.ProfessionalRow["areas"]> => read(get("/service-areas"));
export async function setIssueProfessional(issueId: ID, professionalId: ID | undefined): Promise<void> {
  await put(`/issues/${issueId}/professional`, { professionalId: professionalId ?? null });
}

// ---------- templates, forms, organization ----------

export const listFormTemplates = (): Row<FormTemplate[]> => read(get("/form-templates"));
export const getFormTemplate = (id: ID): Row<FormTemplate> => read(get(`/form-templates/${id}`));
export function saveFormTemplate(input: Omit<FormTemplate, "id" | "updatedAt"> & { id?: ID }): Row<FormTemplate> {
  const { id, ...body } = input;
  return read(id ? patch(`/form-templates/${id}`, body) : post("/form-templates", body));
}
export const listFormRecords = (context: FormContext): Row<{ id: ID; label: string }[]> => read(get("/forms/records", { context }));
export const getFormValues = (context: FormContext, recordId: ID, locale: Locale): Promise<Record<string, string | undefined>> =>
  read(get("/forms/values", { context, recordId, locale }));
export const getOrganization = (): Row<Awaited<ReturnType<typeof Sample.getOrganization>>> => read(get("/organization"));

// ---------- management agreements ----------

/** A refusal with the reasons becomes the same CheckError the screens already handle. */
async function checked<T>(p: Promise<unknown>): Promise<T> {
  try {
    return clean<T>(await p);
  } catch (e) {
    if (e instanceof ApiDetailError && e.code === "checks_failed") throw new CheckError(clean<Check[]>((e.detail as { checks: unknown }).checks));
    throw e;
  }
}

export const listAgreements = (f: { customerId?: ID } = {}): Row<Sample.AgreementRow[]> => read(get("/agreements", { customer_id: f.customerId }));
export const getAgreement = (id: ID): Row<Sample.AgreementRow> => read(get(`/agreements/${id}`));
export const createAgreement = (input: Omit<Sample.AgreementInput, "source" | "fileName">): Promise<ManagementAgreement> =>
  checked(post("/agreements", input));
export const checkNewAgreement = (input: Omit<Sample.AgreementInput, "source" | "fileName">): Row<Check[]> => read(post("/agreements/check", input));
export const getAgreementRecord = (id: ID, locale?: Locale): Row<AgreementRecord> => read(get(`/agreements/${id}/record`, { locale }));
export async function markAgreementSigned(id: ID, on?: string): Promise<void> {
  await post(`/agreements/${id}/sign`, { on });
}
export const findCustomerMatches = (d: Partial<Sample.CustomerDetails>): Row<Sample.CustomerMatch[]> =>
  read(post("/agreements/customer-matches", { taxId: d.taxId, email: d.email, phone: d.phone }));
export const matchProperties = (addresses: string[]): Row<{ text: string; property?: Property }[]> =>
  read(post("/agreements/property-matches", { addresses }));
export const checkAgreementImport = (input: Sample.ImportAgreementInput): Row<Check[]> => read(post("/agreements/import/check", input));
export const importAgreement = (input: Sample.ImportAgreementInput): Promise<Sample.ImportResult> => checked(post("/agreements/import", input));

// ---------- payment requests and reminders ----------

/** The daily job runs on the server (app.cli run-reminders), never from the browser. */
export function runReminderJob(): never {
  throw new Error("The reminder job runs on the server");
}

export async function listPaymentRequests(f: Sample.PaymentRequestFilter = {}): Promise<Sample.PaymentRequestRow[]> {
  const rows = await read<Sample.PaymentRequestRow[]>(get("/payment-requests", { status: f.status, customer_id: f.customerId }));
  // The API nests the customer and the property; the screens' type also has their ids flat.
  return rows.map((r) => ({ ...r, customerId: r.customer.id, propertyId: r.property?.id }));
}
export async function listReminderRules(): Promise<Sample.ReminderRuleRow[]> {
  const [rules, templates] = await Promise.all([read<(Sample.ReminderRuleRow & { templateName: string })[]>(get("/reminder-rules")), listFormTemplates()]);
  return rules.map(({ templateName: _, ...r }) => ({ ...r, template: templates.find((t) => t.id === r.templateId)! }));
}
export async function setReminderRuleActive(id: ID, active: boolean): Promise<void> {
  await patch(`/reminder-rules/${id}`, { active });
}
export const sendPaymentReminder = (requestId: ID, channel?: Channel): Row<OutgoingMessage> => read(post(`/payment-requests/${requestId}/send`, { channel }));
export async function markMessageSent(messageId: ID): Promise<void> {
  await post(`/messages/${messageId}/sent`);
}
export async function setPaymentRequestPaused(requestId: ID, paused: boolean, reason?: string, reviewDate?: string): Promise<void> {
  await (paused ? post(`/payment-requests/${requestId}/pause`, { reason, reviewDate }) : post(`/payment-requests/${requestId}/resume`));
}

// ---------- new requests, payments received, Green Invoice ----------

export const createPaymentRequest = (input: Sample.NewPaymentRequest): Row<Sample.PaymentRequestRow> => read(post("/payment-requests", input));
export async function cancelPaymentRequest(requestId: ID, reason: string): Promise<void> {
  await post(`/payment-requests/${requestId}/cancel`, { reason });
}
export async function recordPayment(requestId: ID, input: { amountMinor: number; paidOn: string; method?: Sample.PaymentRecord["method"]; note?: string }): Promise<void> {
  await post(`/payment-requests/${requestId}/payments`, input);
}
export async function verifyPayment(paymentId: ID): Promise<void> {
  await post(`/payments/${paymentId}/verify`);
}
export async function rejectPayment(paymentId: ID, reason: string): Promise<void> {
  await post(`/payments/${paymentId}/reject`, { reason });
}
export const listDocuments = (f: { status?: Sample.IssuedDocument["status"]; paymentRequestId?: ID } = {}): Row<Sample.IssuedDocument[]> =>
  read(get("/documents", { status: f.status, payment_request_id: f.paymentRequestId }));
export const issueDocument = (paymentId: ID): Row<Sample.IssuedDocument> => read(post(`/payments/${paymentId}/document`));
export const retryDocument = (documentId: ID): Row<Sample.IssuedDocument> => read(post(`/documents/${documentId}/retry`));
export async function linkInvoicingClient(customerId: ID, clientId: string | undefined): Promise<void> {
  await put(`/customers/${customerId}/invoicing-client`, { clientId: clientId ?? null });
}
export const getInvoicing = (): Row<Sample.InvoicingAccount> => read(get("/invoicing"));
export const connectInvoicing = (input: { environment: "sandbox" | "production"; keyId: string; keySecret: string; issueOnVerify: boolean }): Row<Sample.InvoicingAccount> =>
  read(put("/invoicing", input));
export const setIssueOnVerify = (issueOnVerify: boolean): Row<Sample.InvoicingAccount> => read(patch("/invoicing", { issueOnVerify }));
export const testInvoicing = (): Row<Sample.InvoicingAccount> => read(post("/invoicing/test"));
export async function disconnectInvoicing(): Promise<void> {
  await request("DELETE", "/invoicing");
}
export const readContractText = (text: string, kind: "auto" | "agreement" | "lease" = "auto"): Row<Sample.ContractReading> =>
  read(post("/contracts/read-text", { text, kind }));
/** The file goes as the request body, without its name (names of people are kept out of URLs); a file the
 * server cannot read gives the same DocumentError as the browser's reader. */
export async function readPdfText(file: File): Promise<FileText> {
  try {
    return await request<FileText>("POST", "/contracts/text", { raw: file, contentType: "application/octet-stream" });
  } catch (e) {
    if (e instanceof ApiDetailError && e.code === "too_large") throw new DocumentError("too_large");
    if (e instanceof ApiDetailError && e.code === "document_unreadable") throw new DocumentError((e.detail as { problem: DocumentProblem }).problem);
    throw e;
  }
}
export const checkLeaseImport = (input: Sample.LeaseImportInput): Row<Check[]> => read(post("/leases/import/check", input));
export const importLease = (input: Sample.LeaseImportInput): Promise<Sample.LeaseImportResult> => checked(post("/leases/import", input));
export const updateOrganization = (changes: Partial<Sample.Organization>): Row<Sample.Organization> => read(patch("/organization", changes));

// ---------- to-do, dashboard, search ----------

type ApiTodo = {
  kind: Sample.TodoItem["kind"];
  priority: number;
  issue?: Sample.IssueRow;
  waitingDays?: number;
  lease?: Sample.LeaseRow;
  payment?: { id: ID; amountMinor: number; createdAt: string; method: string };
  document?: Sample.IssuedDocument;
  message?: OutgoingMessage;
  customer?: Customer;
  requestId?: ID;
  requestNumber?: number;
  reviewDate?: string;
};

export async function listTodo(): Promise<Sample.TodoItem[]> {
  const items = await read<ApiTodo[]>(get("/todo"));
  return items.map((t): Sample.TodoItem => {
    switch (t.kind) {
      case "urgent_issue":
        return { kind: t.kind, priority: t.priority, issue: t.issue! };
      case "approval":
        return { kind: t.kind, priority: t.priority, issue: t.issue!, waitingDays: t.waitingDays ?? 0 };
      case "verify_payment":
        return { kind: t.kind, priority: t.priority, id: t.payment!.id, customer: t.customer!, amountMinor: t.payment!.amountMinor, reportedAt: t.payment!.createdAt, requestNumber: t.requestNumber };
      case "lease_ending":
        return { kind: t.kind, priority: t.priority, lease: t.lease! };
      case "send_whatsapp":
        return { kind: t.kind, priority: t.priority, message: t.message!, customer: t.customer!, requestNumber: t.requestNumber! };
      case "review_paused":
        return { kind: t.kind, priority: t.priority, customer: t.customer!, requestId: t.requestId!, requestNumber: t.requestNumber!, reviewDate: t.reviewDate! };
      case "document_failed":
        return { kind: t.kind, priority: t.priority, document: t.document!, requestNumber: t.requestNumber! };
    }
  });
}

export const getDashboard = (): Row<Sample.Dashboard> => read(get("/dashboard"));
export const search = (term: string): Row<Sample.SearchResult[]> => (term.trim() ? read(get("/search", { q: term })) : Promise.resolve([]));

// ---------- feedback ----------

export const listFeedback = (): Row<Sample.FeedbackList> => read(get("/feedback"));
export const sendFeedback = (input: Parameters<typeof Sample.sendFeedback>[0]): Row<Sample.FeedbackItem> => read(post("/feedback", input));
export const addFeedbackNote = (id: ID, body: string): Row<Sample.FeedbackItem> => read(post(`/feedback/${id}/notes`, { body }));
export const setFeedbackStatus = (id: ID, status: Sample.FeedbackStatus): Row<Sample.FeedbackItem> => read(patch(`/feedback/${id}`, { status }));
export async function sendErrorReport(report: Sample.ErrorReport): Promise<void> {
  await post("/feedback/errors", report);
}
