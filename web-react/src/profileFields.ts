import type { OnboardingAnswers } from "./api";

// Long-term profile fields — the single source of truth shared by the first-run
// OnboardingPage and the editable ProfilePage. Keys match memory.PROFILE_FIELDS
// on the server (about_user / preferences / assistant_identity / about_assistant).
//
// Grouped into two tabs: "关于我" (who the user is) and "关于 Agent" (the agent's
// identity + how it should behave).
export interface ProfileField {
  key: keyof OnboardingAnswers;
  prompt: string;
  label: string;
  placeholder: string;
}

export interface ProfileGroup {
  id: string;
  tab: string;
  fields: ProfileField[];
}

export const PROFILE_GROUPS: ProfileGroup[] = [
  {
    id: "me",
    tab: "关于我",
    fields: [
      {
        key: "about_user",
        prompt: "whoami",
        label: "我是谁？职业、日常工作、专长或兴趣",
        placeholder: "证券研究员，平时做行业分析，也爱整理读书笔记",
      },
      {
        key: "preferences",
        prompt: "set --prefs",
        label: "我的偏好：输出格式、详略、风格等",
        placeholder: "对比尽量用表格；数字带单位；先结论后细节",
      },
    ],
  },
  {
    id: "agent",
    tab: "关于 Agent",
    fields: [
      {
        key: "assistant_identity",
        prompt: "agent --role",
        label: "Agent 是谁？你希望它扮演的身份 / 角色",
        placeholder: "资深证券研究助理，严谨、重数据、不臆测",
      },
      {
        key: "about_assistant",
        prompt: "agent --style",
        label: "希望 Agent 怎么做？工作方式 / 沟通风格",
        placeholder: "先给结论再给数据，不要寒暄",
      },
    ],
  },
];

// Flat list (onboarding renders all fields in order; also handy for iteration).
export const PROFILE_FIELDS: ProfileField[] = PROFILE_GROUPS.flatMap(
  (g) => g.fields,
);
