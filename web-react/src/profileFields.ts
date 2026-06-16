import type { OnboardingAnswers } from "./api";

// Long-term profile fields — the single source of truth shared by the first-run
// OnboardingPage and the editable ProfilePage. Keys match memory.PROFILE_FIELDS
// on the server (about_user / about_assistant / preferences).
export const PROFILE_FIELDS: {
  key: keyof OnboardingAnswers;
  prompt: string;
  label: string;
  placeholder: string;
}[] = [
  {
    key: "about_user",
    prompt: "whoami",
    label: "你是谁？职业、日常工作、专长或兴趣",
    placeholder: "证券研究员，平时做行业分析，也爱整理读书笔记",
  },
  {
    key: "about_assistant",
    prompt: "assistant --style",
    label: "希望助手怎么帮你？工作方式 / 沟通风格",
    placeholder: "先给结论再给数据，不要寒暄",
  },
  {
    key: "preferences",
    prompt: "set --prefs",
    label: "输出偏好：格式、详略等",
    placeholder: "对比尽量用表格；数字带单位",
  },
];
