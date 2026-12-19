import { createContext, useContext, useMemo, useReducer, type Dispatch, type ReactNode, type SetStateAction } from 'react';
import type { BuildSelection, CasePartInfo, StudioConfig } from '../engine/domain/types';
import type { MobileDrawer } from '../components/studio/MobileDrawerBar';

export interface StudioSessionState {
  config: StudioConfig;
  selection: BuildSelection;
  filterTemplate: string | null;
  primaryWarnings: string[];
  showParticles: boolean;
  galleryOpen: boolean;
  sandboxOpen: boolean;
  mobileDrawer: MobileDrawer;
  leftSidebarCollapsed: boolean;
  rightSidebarCollapsed: boolean;
  selectedPart: CasePartInfo | null;
  loading: boolean;
  contextLost: boolean;
  error: string | null;
}

export type StudioField = keyof StudioSessionState;
export type SidebarSide = 'left' | 'right';

export type StudioAction =
  | { [K in StudioField]: { type: 'set'; key: K; value: SetStateAction<StudioSessionState[K]> } }[StudioField]
  | { type: 'patchConfig'; patch: Partial<StudioConfig> }
  | { type: 'setMobileDrawer'; drawer: MobileDrawer }
  | { type: 'toggleSidebar'; side: SidebarSide }
  | { type: 'collapseSidebar'; side: SidebarSide }
  | { type: 'openGallery' }
  | { type: 'closeGallery' }
  | { type: 'openSandbox' }
  | { type: 'closeSandbox' };

export function createStudioState(
  init: Pick<StudioSessionState, 'config' | 'selection'> & Partial<StudioSessionState>,
): StudioSessionState {
  return {
    filterTemplate: null,
    primaryWarnings: [],
    showParticles: false,
    galleryOpen: false,
    sandboxOpen: false,
    mobileDrawer: 'none',
    leftSidebarCollapsed: false,
    rightSidebarCollapsed: false,
    selectedPart: null,
    loading: true,
    contextLost: false,
    error: null,
    ...init,
  };
}

const sidebarKey = (side: SidebarSide) => (side === 'left' ? 'leftSidebarCollapsed' : 'rightSidebarCollapsed');

export function studioReducer(state: StudioSessionState, action: StudioAction): StudioSessionState {
  switch (action.type) {
    case 'set': {
      const prev = state[action.key];
      const next = typeof action.value === 'function'
        ? (action.value as (p: typeof prev) => typeof prev)(prev)
        : action.value;
      return Object.is(prev, next) ? state : { ...state, [action.key]: next };
    }
    case 'patchConfig':
      return { ...state, config: { ...state.config, ...action.patch } };
    case 'setMobileDrawer':
      return state.mobileDrawer === action.drawer ? state : { ...state, mobileDrawer: action.drawer };
    case 'toggleSidebar': {
      const key = sidebarKey(action.side);
      return { ...state, [key]: !state[key] };
    }
    case 'collapseSidebar': {
      const key = sidebarKey(action.side);
      return state[key] ? state : { ...state, [key]: true };
    }
    case 'openGallery':
      return state.galleryOpen === true ? state : { ...state, galleryOpen: true };
    case 'closeGallery':
      return state.galleryOpen === false ? state : { ...state, galleryOpen: false };
    case 'openSandbox':
      return state.sandboxOpen === true ? state : { ...state, sandboxOpen: true };
    case 'closeSandbox':
      return state.sandboxOpen === false ? state : { ...state, sandboxOpen: false };
    default:
      return state;
  }
}

const StateContext = createContext<StudioSessionState | null>(null);
const DispatchContext = createContext<Dispatch<StudioAction> | null>(null);

export function StudioProvider({ initialState, children }: { initialState: StudioSessionState; children: ReactNode }) {
  const [state, dispatch] = useReducer(studioReducer, initialState);
  return (
    <DispatchContext.Provider value={dispatch}>
      <StateContext.Provider value={state}>{children}</StateContext.Provider>
    </DispatchContext.Provider>
  );
}

export function useStudioState(): StudioSessionState {
  const ctx = useContext(StateContext);
  if (!ctx) throw new Error('useStudioState must be used inside <StudioProvider>');
  return ctx;
}

export function useStudioDispatch(): Dispatch<StudioAction> {
  const ctx = useContext(DispatchContext);
  if (!ctx) throw new Error('useStudioDispatch must be used inside <StudioProvider>');
  return ctx;
}

type Setters = { [K in StudioField]: Dispatch<SetStateAction<StudioSessionState[K]>> };

/** Stable action helpers, including useState-compatible setters for hooks that expect them. */
export function useStudioActions() {
  const dispatch = useStudioDispatch();
  return useMemo(() => {
    const setter = <K extends StudioField>(key: K) =>
      ((value: SetStateAction<StudioSessionState[K]>) =>
        dispatch({ type: 'set', key, value } as StudioAction)) as Setters[K];
    const set = {
      config: setter('config'), selection: setter('selection'), filterTemplate: setter('filterTemplate'),
      primaryWarnings: setter('primaryWarnings'), showParticles: setter('showParticles'),
      galleryOpen: setter('galleryOpen'), sandboxOpen: setter('sandboxOpen'), mobileDrawer: setter('mobileDrawer'),
      leftSidebarCollapsed: setter('leftSidebarCollapsed'), rightSidebarCollapsed: setter('rightSidebarCollapsed'),
      selectedPart: setter('selectedPart'), loading: setter('loading'), contextLost: setter('contextLost'),
      error: setter('error'),
    } satisfies Setters;
    return {
      set,
      setMobileDrawer: (drawer: MobileDrawer) => dispatch({ type: 'setMobileDrawer', drawer }),
      closeMobileDrawer: () => dispatch({ type: 'setMobileDrawer', drawer: 'none' }),
      toggleSidebar: (side: SidebarSide) => dispatch({ type: 'toggleSidebar', side }),
      collapseSidebar: (side: SidebarSide) => dispatch({ type: 'collapseSidebar', side }),
      openGallery: () => dispatch({ type: 'openGallery' }),
      closeGallery: () => dispatch({ type: 'closeGallery' }),
      openSandbox: () => dispatch({ type: 'openSandbox' }),
      closeSandbox: () => dispatch({ type: 'closeSandbox' }),
    };
  }, [dispatch]);
}
