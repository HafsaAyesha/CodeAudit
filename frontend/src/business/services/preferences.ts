/** The user's interface preferences kept in this browser (the theme before sign-in, the
 * sidebar's collapsed state). */
export {
  loadSidebarCollapsed,
  loadTheme as loadSavedTheme,
  saveSidebarCollapsed,
  saveTheme,
} from '../../persistence/storage/preferences'
