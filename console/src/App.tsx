import { Route, Routes } from "react-router-dom";
import { AudioProvider } from "@/audio/AudioProvider";
import { AppShell } from "@/components/AppShell";
import { ToastHost } from "@/components/ToastHost";
import { CallPage } from "@/features/call/CallPage";
import { CallProvider } from "@/features/call/CallProvider";
import { DatasetPage } from "@/features/dataset/DatasetPage";
import { GoldPage } from "@/features/gold/GoldPage";
import { HistoryPage } from "@/features/history/HistoryPage";
import { LabsPage } from "@/features/labs/LabsPage";
import { ModelsPage } from "@/features/models/ModelsPage";
import { ObjectionsRedirect } from "@/features/objections/ObjectionsRedirect";
import { ReviewCountProvider } from "@/features/review/ReviewCount";
import { BotDetail } from "@/features/bots/BotDetail";
import { BotsPage } from "@/features/bots/BotsPage";
import { SettingsPage } from "@/features/settings/SettingsPage";
import { ReviewPage } from "@/features/review/ReviewPage";
import { VoiceTestPage } from "@/features/voicetest/VoiceTestPage";
import { ScriptPage } from "@/features/script/ScriptPage";

export function App() {
  return (
    <CallProvider>
      <ReviewCountProvider>
      <AudioProvider>
        <ToastHost />
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<CallPage />} />
            <Route path="history" element={<HistoryPage />} />
            <Route path="history/:callId" element={<HistoryPage />} />
            <Route path="review" element={<ReviewPage />} />
            <Route path="objections" element={<ObjectionsRedirect />} />
            <Route path="dataset" element={<DatasetPage />} />
            <Route path="gold" element={<GoldPage />} />
            <Route path="labs" element={<LabsPage />} />
            <Route path="models" element={<ModelsPage />} />
            <Route path="voice-test" element={<VoiceTestPage />} />
            <Route path="script" element={<ScriptPage />} />
            <Route path="bots" element={<BotsPage />} />
            <Route path="bots/:id" element={<BotDetail />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="*" element={<CallPage />} />
          </Route>
        </Routes>
      </AudioProvider>
      </ReviewCountProvider>
    </CallProvider>
  );
}
