export type FeatureNoticeInput = {
  enabled: boolean;
  badge: string;
  title: string;
  content: string;
  highlights: { title: string; content: string }[];
  actions: { label: string; url: string }[];
};

export type FeatureNotice = FeatureNoticeInput & { revision: string };

export function featureNoticeStorageKey(revision: string) {
  return `apr:feature_notice:${revision}`;
}
