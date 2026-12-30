import { lazy, Suspense } from 'react'
import { AnimatePresence } from 'framer-motion'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './context/AuthContext'
import { ToastProvider } from './context/ToastContext'
import { ThemeProvider } from './context/ThemeContext'
import AuthGate from './layouts/AuthGate'
import AppLayout from './layouts/AppLayout'
import HomePage from './pages/HomePage'
import Loader from './components/Loader'
import { rulesTarget } from './rules/startParam'
import CryptoSearch from './crypto/CryptoSearch'
import { cryptoTarget } from './crypto/startParam'
import WatchApproveGate from './watch/WatchApproveGate'
import AppDeepLinkGate from './layouts/AppDeepLinkGate'

const RulesPage = lazy(() => import('./rules/RulesPage'))
const AliasPage = lazy(() => import('./alias/AliasPage'))
const CrocodilePage = lazy(() => import('./crocodile/CrocodilePage'))
const SpyPage = lazy(() => import('./spy/SpyPage'))
const PetsPage = lazy(() => import('./pets/PetsPage'))
const BelarusPage = lazy(() => import('./belarus/BelarusPage'))
const ArmyPage = lazy(() => import('./pages/ArmyPage'))
const BillsPage = lazy(() => import('./pages/BillsPage'))
const BirthdaysPage = lazy(() => import('./pages/BirthdaysPage'))
const MafiaPage = lazy(() => import('./mafia/MafiaPage'))
const CasinoPage = lazy(() => import('./pages/CasinoPage'))
const PokerPage = lazy(() => import('./pages/PokerPage'))
const BlackjackPage = lazy(() => import('./pages/BlackjackPage'))
const DurakPage = lazy(() => import('./pages/DurakPage'))
const BoardGamesPage = lazy(() => import('./pages/BoardGamesPage'))
const TennisPage = lazy(() => import('./pages/TennisPage'))
const FeaturesPage = lazy(() => import('./pages/FeaturesPage'))
const ProfilePage = lazy(() => import('./pages/ProfilePage'))
const RemindersPage = lazy(() => import('./pages/RemindersPage'))
const StatsPage = lazy(() => import('./pages/StatsPage'))
const AiUsagePage = lazy(() => import('./pages/AiUsagePage'))
const BotLogsPage = lazy(() => import('./pages/BotLogsPage'))
const ToolsPage = lazy(() => import('./pages/ToolsPage'))
const NotFoundPage = lazy(() => import('./pages/NotFoundPage'))
const TodoPage = lazy(() => import('./pages/TodoPage'))
const IncidentsPage = lazy(() => import('./pages/IncidentsPage'))
const FuckAssetsPage = lazy(() => import('./fuck/FuckAssetsPage'))
const FuckCreatePage = lazy(() => import('./fuck/FuckCreatePage'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))

function PageFallback() {
  return (
    <div className="min-h-[50vh] flex items-center justify-center">
      <Loader scale={0.6} />
    </div>
  )
}

export default function App() {
  const chart = cryptoTarget()
  const rules = rulesTarget()
  return (
    <ThemeProvider>
    <AuthProvider>
      <ToastProvider>
        <BrowserRouter>
          <AuthGate>
            {rules ? <Suspense fallback={<PageFallback />}><RulesPage target={rules} /></Suspense> : chart ? <CryptoSearch target={chart} /> : <>
            <WatchApproveGate />
            <AppDeepLinkGate />
            <AppLayout>
              <AnimatePresence mode="wait">
                <Suspense fallback={<PageFallback />}>
                  <Routes>
                    <Route path="/" element={<HomePage />} />
                    <Route path="/poker" element={<PokerPage />} />
                    <Route path="/blackjack" element={<BlackjackPage />} />
                    <Route path="/durak" element={<DurakPage />} />
                    <Route path="/pets" element={<PetsPage />} />
                    <Route path="/belarus" element={<BelarusPage />} />
                    <Route path="/alias" element={<AliasPage />} />
                    <Route path="/crocodile" element={<CrocodilePage />} />
                    <Route path="/spy" element={<SpyPage />} />
                    <Route path="/boardgames" element={<BoardGamesPage />} />
                    <Route path="/tennis" element={<TennisPage />} />
                    <Route path="/profile" element={<ProfilePage />} />
                    <Route path="/mafia" element={<MafiaPage />} />
                    <Route path="/casino" element={<CasinoPage />} />
                    <Route path="/features" element={<FeaturesPage />} />
                    <Route path="/army" element={<ArmyPage />} />
                    <Route path="/todo" element={<TodoPage />} />
                    <Route path="/incidents" element={<IncidentsPage />} />
                    <Route path="/tools" element={<ToolsPage />} />
                    <Route path="/reminders" element={<RemindersPage />} />
                    <Route path="/birthdays" element={<BirthdaysPage />} />
                    <Route path="/bills" element={<BillsPage />} />
                    <Route path="/stats" element={<StatsPage />} />
                    <Route path="/admin/ai-usage" element={<AiUsagePage />} />
                    <Route path="/admin/logs" element={<BotLogsPage />} />
                    <Route path="/fuck/assets" element={<FuckAssetsPage />} />
                    <Route path="/fuck/new" element={<FuckCreatePage />} />
                    <Route path="/fuck/assets/:id/edit" element={<FuckCreatePage />} />
                    <Route path="/settings" element={<SettingsPage />} />
                    <Route path="/settings/:chatId" element={<SettingsPage />} />
                    <Route path="*" element={<NotFoundPage />} />
                  </Routes>
                </Suspense>
              </AnimatePresence>
            </AppLayout>
            </>}
          </AuthGate>
        </BrowserRouter>
      </ToastProvider>
    </AuthProvider>
    </ThemeProvider>
  )
}
