import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation, useParams } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import Shell from "./components/Shell";
import Tooltip from "./components/Tooltip";
import { seesBuying, seesReceiving } from "./lib/access";
import { AppProvider } from "./state";
import { BatchDetail, Batches } from "./pages/Batches";
import CommonParts from "./pages/CommonParts";
import Bom from "./pages/Bom";
import Dashboard from "./pages/Dashboard";
import Forecast from "./pages/Forecast";
import Item from "./pages/Item";
import Login from "./pages/Login";
import NewRequest from "./pages/NewRequest";
import { OrderDetail, Orders } from "./pages/Orders";
import { RequestDetail } from "./pages/Requests";
import Alternatives from "./pages/Alternatives";
import MarketRisks from "./pages/MarketRisks";
import Approvals from "./pages/Approvals";
import Automation from "./pages/Automation";
import Purchasing, { PurchasingDetail } from "./pages/Purchasing";
import Receiving from "./pages/Receiving";
import Inbox from "./pages/Inbox";
import Shortfalls from "./pages/Shortfalls";
import DemandForecast from "./pages/DemandForecast";
import Budgets from "./pages/Budgets";
import FinishedGoods from "./pages/FinishedGoods";
import Stock from "./pages/Stock";
import Suppliers from "./pages/Suppliers";
import StockForecast from "./pages/StockForecast";

function Protected() {
  const { user, ready } = useAuth();
  const location = useLocation();
  if (!ready) return <div className="empty" role="status">Loading</div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <Shell />;
}

/** A page only some roles may open. The server refuses the data too. */
function Allowed({ action, children }) {
  const { can } = useAuth();
  return can(action) ? children : <div className="empty">You do not have access to this page</div>;
}

/** One address for a requisition. People who may not see prices get the price-free view. */
function Requisition() {
  const { can } = useAuth();
  return can("view_prices") ? <PurchasingDetail /> : <RequestDetail />;
}

/** Old links to the removed request pages go to the requisition under Buying. */
function OldRequest() {
  const { id } = useParams();
  return <Navigate to={id ? `/purchasing/${id}` : "/purchasing"} replace />;
}

/** Pages of the buying work, for the roles that do it. */
function ForRoles({ allow, children }) {
  const { user } = useAuth();
  return allow(user.role) ? children : <div className="empty">You do not have access to this page</div>;
}

function NotFound() {
  return <div className="empty">Page not found</div>;
}

export default function App() {
  return (
    <BrowserRouter basename={import.meta.env.BASE_URL.replace(/\/$/, "") || undefined}>
      <AppProvider>
        <AuthProvider>
          <Tooltip />
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route element={<Protected />}>
              <Route index element={<Dashboard />} />
              <Route path="my-work" element={<Navigate to="/" replace />} />
              <Route path="stock" element={<Stock />} />
              <Route path="stock/:id" element={<Item />} />
              <Route path="common-parts" element={<CommonParts />} />
              <Route path="bom" element={<Bom />} />
              <Route path="forecast" element={<Forecast />} />
              <Route path="stock-forecast" element={<StockForecast />} />
              <Route path="automation" element={<Allowed action="manage_automation"><Automation /></Allowed>} />
              <Route path="alternatives" element={<Alternatives />} />
              <Route path="market-risks" element={<Allowed action="view_market"><MarketRisks /></Allowed>} />
              <Route path="approvals" element={<ForRoles allow={seesBuying}><Approvals /></ForRoles>} />
              <Route path="purchasing" element={<ForRoles allow={seesBuying}><Purchasing /></ForRoles>} />
              <Route path="purchasing/:id" element={<Requisition />} />
              <Route path="demand-forecast" element={<DemandForecast />} />
              <Route path="shortfalls" element={<ForRoles allow={seesBuying}><Shortfalls /></ForRoles>} />
              <Route path="budgets" element={<ForRoles allow={seesBuying}><Budgets /></ForRoles>} />
              <Route path="finished-goods" element={<FinishedGoods />} />
              <Route path="receiving" element={<ForRoles allow={seesReceiving}><Receiving /></ForRoles>} />
              <Route path="inbox" element={<ForRoles allow={seesBuying}><Inbox /></ForRoles>} />
              <Route path="suppliers" element={<Allowed action="view_suppliers"><Suppliers /></Allowed>} />
              <Route path="orders" element={<Orders />} />
              <Route path="orders/:id" element={<OrderDetail />} />
              <Route path="requests" element={<OldRequest />} />
              <Route path="requests/:id" element={<OldRequest />} />
              <Route path="new" element={<NewRequest />} />
              <Route path="batches" element={<Batches />} />
              <Route path="batches/:id" element={<BatchDetail />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Routes>
        </AuthProvider>
      </AppProvider>
    </BrowserRouter>
  );
}
