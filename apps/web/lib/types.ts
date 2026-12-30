export type OfficialPriceReference = {
  provider: string;
  plan: string;
  price: string | null;
  currency: string;
  billing_period: string;
  url: string;
  checked_at: string;
  note: string;
};

export type SourceHealth = {
  score: number;
  label: string;
  reasons: string[];
};

export type PriceTrendPoint = {
  bucket_at: string;
  price_currency: string;
  trusted_lowest_price: string | null;
  median_price: string | null;
  in_stock_count: number;
  observation_count: number;
};

export type ProductCard = {
  slug: string;
  platform: string;
  brand: string;
  display_name: string;
  subtitle: string;
  product_type: string;
  price_currency: string;
  lowest_price: string | null;
  related_lowest_price: string | null;
  offer_count: number;
  in_stock_count: number;
  comparable_offer_count: number;
  trusted_offer_count: number;
  median_price: string | null;
  source_count: number;
  data_quality_score: number;
  data_quality_label: string;
  official_reference: OfficialPriceReference | null;
  last_updated_at: string | null;
  tags: string[];
};

export type Offer = {
  id: number;
  product_slug?: string;
  product_name?: string;
  shop_token: string;
  shop_name: string;
  source_platform: string;
  source_platform_label: string;
  source_kind: string;
  source_kind_label: string;
  original_name: string;
  original_category: string;
  original_description: string;
  description_images?: string[];
  description_available: boolean;
  match_snippet?: string;
  match_terms?: string[];
  goods_type: string;
  price: string | null;
  market_price: string | null;
  currency: string;
  stock_count: number | null;
  stock_status: string;
  /** "in_stock" only when confirmed recently; "unconfirmed" = reported in stock but stale (待确认). */
  stock_state?: string;
  stock_confirmed?: boolean;
  auto_delivery: boolean | null;
  tags: string[];
  risk_flags: string[];
  delivery_type: string;
  is_comparable: boolean;
  service_period: string;
  warranty: string;
  use_scenarios: string[];
  item_fingerprint: string;
  low_price_warning: string | null;
  is_trusted_price: boolean;
  source_health: SourceHealth;
  source_url: string;
  click_count?: number;
  first_seen_at: string;
  last_seen_at: string;
  observed_at: string;
};

export type ProductDetail = ProductCard & {
  description: string;
  highest_price: string | null;
  offer_group_count: number;
  price_breakdown: DeliveryPriceSummary[];
  snapshot_id: number | null;
  snapshot_at: string | null;
  offers: Offer[];
  offer_groups: OfferGroup[];
  history: { observed_at: string; price: string | null; currency: string; stock_status: string }[];
  trend: PriceTrendPoint[];
};

export type ProductHistory = {
  trend: PriceTrendPoint[];
  generated_at?: string | null;
  snapshot_id?: number | null;
};

export type DeliveryPriceSummary = {
  delivery_type: string;
  price_currency: string;
  lowest_price: string | null;
  offer_count: number;
  in_stock_count: number;
};

export type OfferGroup = {
  product_slug: string;
  product_name: string;
  fingerprint: string;
  representative: Offer;
  offer_count: number;
  shop_count: number;
  in_stock_count: number;
  price_currency: string;
  lowest_price: string | null;
  highest_price: string | null;
  click_count?: number;
  latest_observed_at: string | null;
  representative_observed_at?: string | null;
};

export type OfferPage = {
  items: Offer[];
};

export type OfferGroupPage = {
  items: OfferGroup[];
  total: number;
  offer_total: number;
  snapshot_id: number | null;
};

export type CatalogOfferGroupPage = OfferGroupPage & {
  in_stock_count: number;
  comparable_offer_count: number;
  trusted_offer_count: number;
  metrics_note: string;
  last_updated_at: string | null;
  snapshot_at: string | null;
};

export type GroupOffers = {
  items: Offer[];
};

export type ShopDetail = {
  token: string;
  name: string;
  description?: string;
  source_url: string;
  platform: string;
  source_platform: string;
  source_platform_label: string;
  source_kind: string;
  source_kind_label: string;
  status: string;
  first_seen_at: string;
  last_success_at: string | null;
  last_seen_at: string | null;
  consecutive_failures: number;
  source_health: SourceHealth;
  offer_count: number;
  today_clicks?: number;
  total_clicks?: number;
  products: ShopProduct[];
  trust_signals?: ShopTrustSignals | null;
  offers: Offer[];
};

export type ShopTrustSignals = {
  computed_at: string;
  listed_days: number | null;
  offer_lifetime: { window_days: number; median_days: number | null; sample_size: number };
  churn: { window_days: number; new_count: number | null; gone_count: number | null; sample_size: number };
  price_changes: { window_days: number; change_count: number | null; per_offer: number | null; offer_sample_size: number };
  low_price: { flagged_count: number; share: number | null; sample_size: number };
  warranty_mix: { warranty: string; count: number }[];
  warranty_sample_size: number;
  auto_delivery: { auto_count: number; manual_count: number; unknown_count: number; share: number | null; sample_size: number };
  corrections: { total: number; resolved: number; merchant_responded: number };
};

export type OfferDetail = Offer & {
  shop_signals?: ShopTrustSignals | null;
};

export type ShopProduct = {
  slug: string;
  display_name: string;
  offer_count: number;
  in_stock_count: number;
};

export type ShopCard = {
  token: string;
  name: string;
  source_url: string;
  source_platform: string;
  source_platform_label: string;
  offer_count: number;
  in_stock_count: number;
  product_count: number;
  first_seen_at: string;
  last_seen_at: string | null;
  last_success_at: string | null;
  product_slugs: string[];
};

export type ShopListResponse = {
  items: ShopCard[];
  total: number;
};

export type SiteNotice = {
  enabled: boolean;
  badge: string;
  title: string;
  content: string;
  link_text?: string;
  link_url?: string;
};

export type CommunityNotice = {
  enabled: boolean;
  title: string;
  desc: string;
  qq_group: string;
  qq_url?: string;
  btn_text: string;
};

export type AlipayPacket = {
  enabled: boolean;
  title: string;
  badge: string;
  headline: string;
  description: string;
};

export type Meta = {
  alipay_packet_enabled?: boolean;
  platforms: string[];
  brands: string[];
  source_platforms: { id: string; label: string }[];
  product_types: string[];
  tags: string[];
  advertise_enabled?: boolean;
  ad_slots_enabled?: boolean;
  relay_hub_enabled?: boolean;
  relay_station_count?: number;
  bot_enabled?: boolean;
  site_notice?: SiteNotice | null;
  community_notice?: CommunityNotice | null;
};

export const AD_PLACEMENTS = ["home_hero", "catalog_top", "product_offers", "relay_hub", "claude_feed", "claude_detail", "openai_feed", "openai_detail", "gemini_feed", "gemini_detail", "shop_submit", "sidebar"] as const;
export type AdPlacement = (typeof AD_PLACEMENTS)[number];

export type AdSlotPublic = {
  id: number;
  placement: AdPlacement | string;
  title: string;
  description: string;
  sponsor_name: string;
  badge: string;
  cta_text: string;
  link_url: string;
  image_url: string;
};

export type AdSlotListOut = {
  items: AdSlotPublic[];
  enabled: boolean;
};

export type ContextualAds = { feed?: AdSlotPublic[]; detail?: AdSlotPublic[]; toolbar?: AdSlotPublic[] };

export type AdSlotAdmin = AdSlotPublic & {
  sort_order: number;
  is_enabled: boolean;
  starts_at: string | null;
  ends_at: string | null;
  click_count: number;
  created_at: string | null;
  updated_at: string | null;
};

export type AdSlotInput = {
  placement: AdPlacement;
  title: string;
  description: string;
  sponsor_name: string;
  badge: string;
  cta_text: string;
  link_url: string;
  image_url: string;
  sort_order: number;
  is_enabled: boolean;
  starts_at: string | null;
  ends_at: string | null;
};

export type HomeBannerKind = "sponsor" | "news" | "recommendation";
export type HomeBannerTheme = "jade" | "blue" | "sand";
export type HomeBannerNavigation = "radial" | "expand" | "fade" | "direct" | "new_tab";
export type HomeBannerInput = {
  content_type: HomeBannerKind;
  theme: HomeBannerTheme;
  title: string;
  description: string;
  sponsor_name: string;
  cta_text: string;
  link_url: string;
  image_url: string;
  mobile_image_url: string;
  logo_url: string;
  image_alt: string;
  video_url: string;
  video_autoplay: boolean;
  image_only: boolean;
  navigation_mode: HomeBannerNavigation;
  content_id: number | null;
  published_at: string | null;
  starts_at: string | null;
  ends_at: string | null;
  is_enabled: boolean;
};
export type HomeBannerPublic = Omit<HomeBannerInput, "content_id" | "starts_at" | "ends_at" | "is_enabled"> & { id: number };
export type HomeBannerAdmin = HomeBannerInput & { id: number; sort_order: number; click_count: number; content_available: boolean };
export type HomeBannerMotion = {
  interval_ms: number;
  transition_ms: number;
  shrink_enabled: boolean;
  shrink_delay_ms: number;
  shrink_duration_ms: number;
  settled_height: "compact" | "standard" | "tall";
};
export type HomeBannerSettings = { enabled: boolean; autoplay: boolean; motion: HomeBannerMotion };
export type HomeBannerList = HomeBannerSettings & { items: HomeBannerPublic[] };
export type HomeBannerAdminList = HomeBannerSettings & { items: HomeBannerAdmin[] };
export type HomeBannerContent = CommunitySkillSummary & { video_url: string; video_poster_url: string };
export type HomeBannerContentPage = Omit<CommunitySkillPage, "items"> & { items: HomeBannerContent[] };

export type RelayPelicanArtworkSummary = {
  id: number;
  checked_at: string;
  latency_ms: number;
  first_token_ms: number | null;
  probe_model: string;
};

export type RelayPelicanArtworkDetail = RelayPelicanArtworkSummary & {
  station_id: number;
  prompt: string;
  response_html: string;
};

export type RelayHealth = {
  status: string;
  checked_at: string | null;
  probe_model: string;
  probe_protocol: string;
  latency_ms: number | null;
  connect_latency_ms: number | null;
  availability_7d: number | null;
  sample_count_7d: number;
  diagnostic_count_7d: number;
  cache_hit_rate_24h: number | null;
  cache_sample_count_24h: number;
  cache_attempt_count_24h: number;
  cache_probe_status: string | null;
  first_token_p50_ms: number | null;
  first_token_sample_count_24h: number;
  success_rate_24h: number | null;
  sample_count_24h: number;
  diagnostic_count_24h: number;
  p95_latency_ms: number | null;
  recent_samples?: { checked_at: string; status: string; latency_ms: number }[];
  pelican_artworks?: RelayPelicanArtworkSummary[];
  pelican_latest_status?: string | null;
  pelican_latest_error?: string | null;
  pelican_latest_at?: string | null;
  pelican_sample_count?: number;
};

export type RelayHistoryDay = {
  date: string;
  sample_count: number;
  success_count: number;
  diagnostic_count: number;
  availability: number | null;
  candy_passed_count: number;
  candy_failed_count: number;
  candy_pass_rate: number | null;
  latency_p50_ms: number | null;
  first_token_p50_ms: number | null;
};

export type RelayIncident = {
  kind: "outage" | "candy_degradation";
  started_at: string;
  last_failed_at: string;
  ended_at: string | null;
  ongoing: boolean;
  probe_count: number;
  status: string | null;
  http_status_class: string | null;
};

export type RelayHistory = {
  station_id: number;
  probe_model: string;
  probe_protocol: string;
  timezone: string;
  days: number;
  window_start: string;
  window_end: string;
  daily: RelayHistoryDay[];
  incidents: RelayIncident[];
};

export type RelayModelInfo = {
  id: string;
  name: string;
  description: string;
  provider: string;
  context_token_limit: number | null;
  input_token_limit: number | null;
  output_token_limit: number | null;
  capabilities: string[];
};

export type RelayGroup = {
  id: string;
  name: string;
  ratio: number | null;
  effective_ratio?: number | null;
  description?: string;
  models: string[] | null;
};

export type RelayGroupCatalog = {
  status: string;
  source: "" | "key_billing" | "public_pricing" | "public_model_plaza";
  checked_at: string | null;
  synced_at: string | null;
  groups: RelayGroup[];
};

export type RelayModelCatalog = {
  status: string;
  checked_at: string | null;
  synced_at: string | null;
  models: RelayModelInfo[];
  truncated: boolean;
  group_catalog: RelayGroupCatalog;
};

export type RelayStationPublic = {
  id: number;
  name: string;
  url: string;
  tagline: string;
  description: string;
  supported_models: string[];
  model_catalog: RelayModelCatalog;
  model_count?: number;
  models_deferred?: boolean;
  groups: RelayGroup[];
  price_note: string;
  billing_note: string;
  tags: string[];
  is_sponsored: boolean;
  click_count: number;
  updated_at: string | null;
  health?: RelayHealth;
};

export type RelayStationListOut = {
  items: RelayStationPublic[];
  total: number;
  enabled: boolean;
};

export type RelayPageSnapshot = {
  schema_version: "pricememo.relays.v1";
  revision: string;
  generated_at: string;
  relays: RelayStationListOut;
  sponsors: AdSlotListOut;
  advertise_enabled: boolean;
};

export type RelayStationAdmin = RelayStationPublic & {
  base_url: string;
  has_api_key: boolean;
  probe_protocol: "openai" | "anthropic" | "gemini";
  probe_model: string;
  monitor_enabled: boolean;
  review_status: string;
  contact_email: string;
  submission_note: string;
  is_enabled: boolean;
  sort_order: number;
  created_at: string | null;
};

export type RelayStationInput = {
  base_url: string;
  api_key?: string;
  probe_protocol: "openai" | "anthropic" | "gemini";
  probe_model: string;
  monitor_enabled: boolean;
  name: string;
  url: string;
  tagline: string;
  description: string;
  supported_models: string[];
  groups: RelayGroup[];
  price_note: string;
  billing_note: string;
  tags: string[];
  is_sponsored: boolean;
  is_enabled: boolean;
  sort_order: number;
};

export type CatalogResponse = {
  items: ProductCard[];
  total: number;
  offer_count: number;
  in_stock_count: number;
  comparable_offer_count: number;
  trusted_offer_count: number;
  metrics_note: string;
  snapshot_id: number | null;
  snapshot_at: string | null;
};

export type PublicCorrection = {
  id: number;
  offer_id: number | null;
  kind: string;
  public_summary: string;
  merchant_response: string;
  resolved_at: string | null;
  created_at: string;
};

export type PublicCorrectionPage = {
  items: PublicCorrection[];
  total: number;
};

export type RelatedProductSummary = {
  slug: string;
  platform: string;
  display_name: string;
  subtitle: string;
  product_type: string;
};

export type CommunitySkillSummary = {
  id: number;
  slug: string;
  cover_url?: string;
  kind: "benchmark" | "skill" | "article" | string;
  title: string;
  subtitle: string;
  summary: string;
  author_name: string;
  author_url: string;
  repo_url: string;
  stars_count: number;
  install_command: string;
  prompt_template: string;
  demo_url: string;
  demo_type: "none" | "pelican_arena" | "pelican_astra_comparison" | "iframe" | string;

  tags: string[];
  target_models: string[];
  related_product_slug: string | null;
  is_pinned: boolean;
  is_visible: boolean;
  sort_order: number;
  view_count: number;
  copy_count: number;
  created_at: string;
  updated_at: string;
};

export type CommunitySkillDetail = CommunitySkillSummary & {
  content_markdown: string;
  prompt_template: string;
  related_product: RelatedProductSummary | null;
};

export type CommunitySkillPage = {
  items: CommunitySkillSummary[];
  total: number;
  page: number;
  page_size: number;
  kinds: string[];
  all_tags: string[];
};

export type AdminCommunitySkillCreate = {
  slug: string;
  kind: string;
  title: string;
  subtitle?: string;
  summary?: string;
  content_markdown?: string;
  prompt_template?: string;
  author_name?: string;
  author_url?: string;
  repo_url?: string;
  stars_count?: number;
  install_command?: string;
  demo_url?: string;
  demo_type?: string;
  tags?: string[];
  target_models?: string[];
  related_product_slug?: string | null;
  is_pinned?: boolean;
  is_visible?: boolean;
  sort_order?: number;
};

export type AdminCommunitySkillUpdate = Partial<AdminCommunitySkillCreate>;

export type User = {
  id: number;
  email: string | null;
  nickname: string;
  avatar_url: string;
  has_qq_bound: boolean;
  has_password?: boolean;
  created_at: string;
};

export type AuthSessionState = {
  authenticated: boolean;
  user: User | null;
};

export type UserBotBinding = {
  id: number;
  channel: string;
  target_id: string;
  is_active: boolean;
  notify_price_drop: boolean;
  notify_price_hike: boolean;
  created_at: string;
};

export type UserProfileResponse = {
  user: User;
  qq_bot_binding: UserBotBinding | null;
  bot_enabled?: boolean;
};

export type QQBotBindingStartResponse = {
  session_id: string;
  bind_code: string;
  qrcode_url?: string;
  expires_in_seconds: number;
  instruction: string;
};

export type RewardType = "coupon" | "account";

export type ShopCoupon = {
  id: number;
  reward_type?: RewardType;
  name: string;
  code: string;
  usage_note?: string;
  allow_lucky_drop?: boolean;
  discount_amount: number | string;
  min_spend: number | string;
  shop_id?: number | null;
  shop_name: string;
  shop_url: string;
  is_assigned: boolean;
  assigned_at?: string | null;
  expires_at: string;
  is_used: boolean;
  created_at: string;
  coupon_batch_id?: number;
  campaign_id?: number | null;
};

export type UserCouponListOut = {
  items: ShopCoupon[];
  count: number;
};

export type CouponClaimResponse = {
  success: boolean;
  message: string;
  coupon?: ShopCoupon | null;
};

export type CouponDropStatus = {
  enabled: boolean;
  probability: number;
  has_stock: boolean;
  remaining_stock: number;
  has_coupon_stock?: boolean;
  has_account_stock?: boolean;
  eligible_for_account?: boolean;
  account_min_age_minutes?: number;
};

export type AdminCouponStats = {
  total_coupons: number;
  assigned_coupons: number;
  unassigned_coupons: number;
  unassigned_coupon_rewards?: number;
  unassigned_account_rewards?: number;
  used_coupons: number;
  total_campaigns: number;
  drop_enabled: boolean;
  drop_probability: number;
  dynamic_drop: boolean;
  daily_drop_limit: number;
  account_drop_share?: number;
  account_daily_drop_limit?: number;
  account_cooldown_days?: number;
  max_account_cooldown_days?: number;
  account_min_register_minutes?: number;
  drop_trigger_count: number;
  expired_unassigned_coupons?: number;
};

export type AdminCouponSettingsUpdate = {
  drop_enabled?: boolean;
  drop_probability?: number;
  dynamic_drop?: boolean;
  daily_drop_limit?: number;
  account_drop_share?: number;
  account_daily_drop_limit?: number;
  account_cooldown_days?: number;
  account_min_register_minutes?: number;
};

export type AdminCouponImportRequest = {
  reward_type?: RewardType;
  name: string;
  discount_amount: number;
  min_spend: number;
  expires_at?: string | null;
  shop_id?: number | null;
  shop_name: string;
  shop_url: string;
  usage_note?: string;
  allow_lucky_drop?: boolean;
  coupon_batch_id: number;
  codes_text: string;
};

export type AdminCouponImportResponse = {
  success: boolean;
  imported_count: number;
  skipped_count: number;
  message: string;
};

export type AdminCouponPageOut = {
  items: ShopCoupon[];
  total: number;
  page: number;
  page_size: number;
};

export type CampaignRead = {
  id: number;
  campaign_code: string;
  title: string;
  reward_type?: RewardType;
  coupon_batch_id: number;
  shop_id?: number | null;
  shop_url?: string | null;
  shop_name?: string | null;
  max_per_user: number;
  total_quota: number;
  claimed_count: number;
  is_active: boolean;
  expires_at: string;
  created_at: string;
};

export type AdminCampaignCreate = {
  campaign_code: string;
  title: string;
  reward_type?: RewardType;
  coupon_batch_id: number;
  shop_id?: number | null;
  shop_url?: string | null;
  shop_name?: string | null;
  max_per_user: number;
  total_quota: number;
  expires_at?: string | null;
};

export type AdminUserItem = {
  id: number;
  email: string | null;
  nickname: string;
  avatar_url: string;
  has_qq_bound: boolean;
  has_bot_bound: boolean;
  bot_channel: string | null;
  bot_target_id: string | null;
  bot_active: boolean;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
  last_login_ip: string;
  last_active_at: string | null;
  session_duration_seconds: number;
  total_duration_seconds: number;
  is_online: boolean;
  button_click_count: number;
  coupon_count: number;
  active_coupon_count: number;
  used_coupon_count: number;
};

export type AdminUserPageOut = {
  items: AdminUserItem[];
  total: number;
  page: number;
  limit: number;
};

export type AdminUserStatsOut = {
  total_users: number;
  active_today: number;
  active_7d: number;
  online_now: number;
  total_clicks: number;
  total_coupons_held: number;
};

export type AdminUserSessionItem = {
  token: string;
  ip_address: string;
  user_agent: string;
  created_at: string;
  last_active_at: string | null;
  duration_seconds: number;
  is_active: boolean;
};

export type AdminUserActionLogItem = {
  id: number;
  action_type: string;
  action_name: string;
  target_id: string;
  page: string;
  ip_address: string;
  extra_data: Record<string, unknown>;
  created_at: string;
};

export type AdminUserDetailOut = {
  user: AdminUserItem;
  sessions: AdminUserSessionItem[];
  coupons: ShopCoupon[];
  action_logs: AdminUserActionLogItem[];
  bot_bindings: UserBotBinding[];
  subscription_count: number;
};

export type AdminBroadcastAudienceOut = {
  total_users: number;
  email_users: number;
  bot_users: number;
  total_reach: number;
};

export type AdminBroadcastCreate = {
  operation_key: string;
  title: string;
  content: string;
  channels: string[];
};

export type AdminBroadcastItem = {
  id: number;
  operation_key: string;
  title: string;
  content: string;
  channels: string[];
  target_user_count: number;
  email_sent_count: number;
  bot_sent_count: number;
  status: string;
  created_by: string;
  created_at: string;
};

export type UserTotpEntry = {
  id: number;
  name: string;
  issuer: string;
  secret: string;
  digits: 6 | 8;
  period: number;
  note: string;
  created_at: string;
  updated_at: string;
};

export type UserTotpListOut = {
  items: UserTotpEntry[];
  count: number;
};

export type UserShopItem = {
  intake_id: number;
  source_url: string;
  source_platform: string;
  source_platform_label: string;
  status: string;
  workflow_status: string;
  decision_note: string;
  failure_reason: string;
  product_count: number;
  shop_token: string;
  shop_url: string;
  shop_name: string;
  description: string;
  shop_status: string;
  shop_is_visible: boolean;
  offer_count: number;
  total_clicks: number;
  last_success_at: string | null;
  can_edit: boolean;
  is_shop_linked: boolean;
  created_at: string;
  updated_at: string;
};

export type UserShopListOut = {
  items: UserShopItem[];
  count: number;
};

export type UserRelayItem = {
  id: number;
  name: string;
  url: string;
  tagline: string;
  description: string;
  supported_models: string[];
  groups: RelayGroup[];
  price_note: string;
  billing_note: string;
  tags: string[];
  base_url: string;
  has_api_key: boolean;
  probe_protocol: "openai" | "anthropic" | "gemini";
  probe_model: string;
  monitor_enabled: boolean;
  review_status: string;
  is_enabled: boolean;
  is_sponsored: boolean;
  click_count: number;
  contact_email: string;
  health?: RelayHealth;
  created_at: string | null;
  updated_at: string | null;
};

export type UserRelayListOut = {
  items: UserRelayItem[];
  count: number;
};

export type UserRelayUpdateInput = {
  name?: string;
  tagline?: string;
  description?: string;
  supported_models?: string[];
  groups?: RelayGroup[];
  price_note?: string;
  billing_note?: string;
  tags?: string[];
  base_url?: string;
  api_key?: string;
  probe_protocol?: "openai" | "anthropic" | "gemini";
  probe_model?: string;
};

export type WeeklyReportSummary = {
  week: string;
  year: number;
  week_number: number;
  starts_at: string;
  ends_at: string;
  headline: string;
};

export type WeeklyReportListOut = { items: WeeklyReportSummary[] };

export type WeeklyReportPriceChange = {
  slug: string;
  display_name: string;
  brand: string;
  price_currency: string;
  trusted_lowest_price: string | null;
  previous_trusted_lowest_price: string | null;
  change_percent: number | null;
  observation_count: number;
};

export type WeeklyReportShop = { token: string; name: string };
export type WeeklyReportShopBlock = { count: number; items: WeeklyReportShop[] };

export type WeeklyReportRelay = {
  id: number;
  name: string;
  sample_count: number;
  success_rate: number | null;
  candy_sample_count: number;
  candy_pass_rate: number | null;
};

export type WeeklyReport = WeeklyReportSummary & {
  price_currency: string;
  products: WeeklyReportPriceChange[];
  drops: WeeklyReportPriceChange[];
  rises: WeeklyReportPriceChange[];
  new_shops: WeeklyReportShopBlock;
  stopped_shops: WeeklyReportShopBlock;
  relays: WeeklyReportRelay[] | null;
  corrections_resolved: number;
  previous_week: string | null;
  next_week: string | null;
  generated_at: string;
};
