import { useEffect, useState } from "react";
import { Routes, Route, Navigate, useNavigate } from "react-router-dom";
import ChatPage from "./pages/ChatPage";
import SkillsPage from "./pages/SkillsPage";
import ProfilePage from "./pages/ProfilePage";
import OnboardingPage from "./pages/OnboardingPage";
import { getOnboarding } from "./api";

// Top-level router + first-run gate.
//   - undetermined : still checking /api/onboarding (brief)
//   - false        : never onboarded -> force the onboarding screen
//   - true         : normal app (chat + skills pages)
export default function App() {
  const [bootstrapped, setBootstrapped] = useState<boolean | null>(null);

  useEffect(() => {
    getOnboarding()
      .then((r) => setBootstrapped(!!r.bootstrapped))
      .catch(() => setBootstrapped(true)); // on error, don't block the app
  }, []);

  if (bootstrapped === null) {
    return (
      <div className="h-full flex items-center justify-center text-term-muted text-sm">
        加载中…
      </div>
    );
  }

  if (!bootstrapped) {
    // Gate everything behind onboarding until it's completed or skipped.
    return (
      <Routes>
        <Route
          path="*"
          element={<OnboardingPage onDone={() => setBootstrapped(true)} />}
        />
      </Routes>
    );
  }

  return (
    <Routes>
      <Route path="/" element={<ChatPage />} />
      <Route path="/skills" element={<SkillsPage />} />
      <Route path="/profile" element={<ProfilePage />} />
      {/* Onboarding still reachable post-bootstrap to re-edit, if linked. */}
      <Route path="/onboarding" element={<OnboardingRedirectOrEdit />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

// Allow re-running onboarding deliberately (e.g. a future "edit profile" link).
function OnboardingRedirectOrEdit() {
  const navigate = useNavigate();
  return <OnboardingPage onDone={() => navigate("/", { replace: true })} />;
}
