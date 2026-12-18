/** Single source of truth for product branding in the frontend.
 * Every user-visible surface (metadata, landing, login, dashboard
 * shell, error pages) reads the name from here so it can never
 * drift back to the pre-Careluma generic name on one page only. */
export const BRAND_NAME = "Careluma";

/** Plain-language descriptor shown under/next to the brand name. */
export const BRAND_DESCRIPTOR = "Clinic voice receptionist";
