import { ApiError, ApiFailureCategory, ApiRequestDiagnostics } from "./api";

export interface BillingPlan { id:string; name:string; description:string; monthly_price_minor:number; currency:string; display_order:number; active:boolean; features?:Record<string,boolean>; }
export interface BillingSubscription { id:string; user_id:string; plan_id:string; status:"trialing"|"active"|"past_due"|"unpaid"|"paused"|"canceled"|"expired"; provider:string; provider_customer_id:string|null; provider_subscription_id:string|null; trial_started_at:string|null; trial_ends_at:string|null; current_period_start:string|null; current_period_end:string|null; cancel_at_period_end:boolean; canceled_at:string|null; }
export interface EntitlementSnapshot { plan:BillingPlan; plan_id:string; features:Record<string,boolean>; limits:Record<string,{limit:number;reset_period:string}>; subscription:BillingSubscription|null; }
export interface UsageMetric { used:number; limit:number; remaining:number|null; reset_period:string; }
export interface UsageSummary { period_start:string; plan_id:string; metrics:Record<string,UsageMetric>; notifications:Array<{metric:string;threshold_percent:number;used:number;limit_value:number;created_at:string}>; }
export interface BillingEvent { id:string; provider:string; event_type:string; processed_at:string|null; created_at:string; payload:Record<string,unknown>; }

const PROD="https://research-76vr.onrender.com";
const configured=(import.meta.env.VITE_API_BASE_URL??"").trim();
const host=typeof window!=="undefined"?window.location.hostname:"";
const local=host==="localhost"||host==="127.0.0.1"||host==="[::1]";
const API_BASE=(configured&&(!local||!/^https?:\/\/(localhost|127\.0\.0\.1)/i.test(configured)))?configured:(local?(configured||"http://localhost:8000"):PROD);
const csrf=()=>document.cookie.split(";").map(x=>x.trim()).find(x=>x.startsWith("mr_csrf="))?.slice(8)??sessionStorage.getItem("mr_csrf_token");
const BILLING_REQUEST_TIMEOUT_MS = 30_000;

function reportBillingFailure(error: ApiError): void {
  if (!error.diagnostics || typeof console === "undefined" || typeof console.warn !== "function") return;
  console.warn("ProfitForge entitlement/billing request failed.", {
    category: error.diagnostics.category,
    method: error.diagnostics.method,
    path: error.diagnostics.path,
    status: error.status,
    durationMs: error.diagnostics.durationMs,
    requestId: error.diagnostics.requestId,
  });
}

async function csrfToken(): Promise<string> {
  const startedAt = Date.now();
  const controller = new AbortController();
  const timeout = globalThis.setTimeout(() => controller.abort(), BILLING_REQUEST_TIMEOUT_MS);
  try {
    const response = await fetch(API_BASE+"/api/auth/csrf",{credentials:"include",signal:controller.signal});
    const diagnostics:ApiRequestDiagnostics={category:response.ok?"protocol":"http",method:"GET",path:"/api/auth/csrf",durationMs:Date.now()-startedAt,requestId:response.headers.get("X-Request-ID")??response.headers.get("X-Correlation-ID")};
    if(!response.ok){
      const error=new ApiError("Unable to initialize secure billing actions.",response.status,null,{...diagnostics,category:"http"});
      reportBillingFailure(error);
      throw error;
    }
    const token=response.headers.get("X-CSRF-Token");
    if(!token){
      const error=new ApiError("The API did not return a CSRF token.",503,null,{...diagnostics,category:"protocol"});
      reportBillingFailure(error);
      throw error;
    }
    sessionStorage.setItem("mr_csrf_token",token);
    return token;
  } catch(error) {
    if(error instanceof ApiError)throw error;
    const failure=new ApiError(controller.signal.aborted?"The billing security-token request timed out.":"Unable to retrieve the billing security token.",0,null,{
      category:controller.signal.aborted?"timeout":"network",
      method:"GET",
      path:"/api/auth/csrf",
      durationMs:Date.now()-startedAt,
      requestId:null,
    });
    reportBillingFailure(failure);
    throw failure;
  } finally {
    globalThis.clearTimeout(timeout);
  }
}

async function billingRequest<T>(path:string,init:RequestInit={}):Promise<T>{
  const method=(init.method??"GET").toUpperCase();
  const safePath=path.split("?")[0]||"/";
  const startedAt=Date.now();
  const headers=new Headers(init.headers);
  if(!headers.has("Content-Type"))headers.set("Content-Type","application/json");
  if(method!=="GET"){
    let token=csrf();
    if(!token)token=await csrfToken();
    headers.set("X-CSRF-Token",token);
  }
  const controller=new AbortController();
  const timeout=globalThis.setTimeout(()=>controller.abort(),BILLING_REQUEST_TIMEOUT_MS);
  try{
    const response=await fetch(API_BASE+"/api"+path,{...init,credentials:"include",headers,signal:controller.signal});
    const diagnostics:ApiRequestDiagnostics={
      category:response.ok?"protocol":"http",
      method,
      path:safePath,
      durationMs:Date.now()-startedAt,
      requestId:response.headers.get("X-Request-ID")??response.headers.get("X-Correlation-ID"),
    };
    if(!response.ok){
      let detail:unknown=null;
      try{const body=await response.json() as {detail?:unknown;message?:unknown};detail=body.detail??body.message??null}catch{/* response body intentionally omitted from diagnostics */}
      const message=typeof detail==="string"&&detail.trim()?detail.trim():`Billing request failed: ${response.status}`;
      const error=new ApiError(message,response.status,detail,{...diagnostics,category:"http"});
      reportBillingFailure(error);
      throw error;
    }
    if(response.status===204)return undefined as T;
    try{return await response.json() as T}
    catch{
      const error=new ApiError("The billing API returned an invalid response.",response.status,null,{...diagnostics,category:"malformed_response"});
      reportBillingFailure(error);
      throw error;
    }
  }catch(error){
    if(error instanceof ApiError)throw error;
    const failure=new ApiError(controller.signal.aborted?"The billing API request timed out.":"Unable to reach the billing API.",0,null,{
      category:controller.signal.aborted?"timeout":"network",
      method,
      path:safePath,
      durationMs:Date.now()-startedAt,
      requestId:null,
    });
    reportBillingFailure(failure);
    throw failure;
  }finally{
    globalThis.clearTimeout(timeout);
  }
}
export const getBillingPlans=()=>billingRequest<{plans:BillingPlan[];billing_test_mode:boolean}>("/billing/plans");
export const getEntitlements=()=>billingRequest<EntitlementSnapshot>("/billing/entitlements");

export async function getEntitlementsWithRetry(attempts = 3, delayMs = 500): Promise<EntitlementSnapshot> {
  let lastError: unknown;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      return await getEntitlements();
    } catch (error) {
      lastError = error;
      if (attempt + 1 < attempts) {
        await new Promise<void>(resolve => globalThis.setTimeout(resolve, delayMs));
      }
    }
  }
  throw lastError instanceof Error ? lastError : new Error("Unable to resolve account entitlements.");
}

export type PlanFeatureAvailability = "included" | "not-included" | "unavailable";

export function getPlanFeatureAvailability(
  plan: Pick<BillingPlan, "features">,
  feature: string,
): PlanFeatureAvailability {
  if (!plan.features || typeof plan.features[feature] !== "boolean") return "unavailable";
  return plan.features[feature] ? "included" : "not-included";
}
export const getSubscription=()=>billingRequest<{plan:BillingPlan;subscription:BillingSubscription|null;plan_id:string}>("/billing/subscription");
export const getUsage=()=>billingRequest<UsageSummary>("/billing/usage");
export const getBillingHistory=()=>billingRequest<{events:BillingEvent[]}>("/billing/history");
export const startProTrial=(days=14)=>billingRequest<{subscription:BillingSubscription}>("/billing/trial",{method:"POST",body:JSON.stringify({days})});

export const startCheckout=(plan_id:string)=>billingRequest<{checkout_url:string;checkout_session_id:string;provider:string;plan_id:string}>("/billing/checkout",{method:"POST",body:JSON.stringify({plan_id})});
export const changePlan=(plan_id:string)=>billingRequest<{status:string;plan_id?:string;checkout_url?:string;checkout_session_id?:string;subscription?:BillingSubscription}>("/billing/change",{method:"POST",body:JSON.stringify({plan_id})});
export const cancelSubscription=(at_period_end=true)=>billingRequest<Record<string,unknown>>("/billing/cancel",{method:"POST",body:JSON.stringify({at_period_end})});
export const resumeSubscription=()=>billingRequest<Record<string,unknown>>("/billing/resume",{method:"POST"});

export const reconcileCheckout=(session_id:string)=>billingRequest<{status:string;plan_id:string;subscription:BillingSubscription}>("/billing/reconcile",{method:"POST",body:JSON.stringify({session_id})});

export function hasEnhancedSignalEntitlement(snapshot: EntitlementSnapshot | null): boolean {
  return snapshot?.features?.enhanced_signal === true;
}
