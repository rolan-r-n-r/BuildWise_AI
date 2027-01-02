import React, { useState, useRef, useCallback, useMemo, useEffect, useLayoutEffect } from 'react';
import ReactDOM from 'react-dom';
import type {
  FloorPlanRequest,
  FloorPlanResponse,
  RoomPlacement,
  MultiStoreyBuildingModel,
  SingleFloorPlanModel,
  SitePlanModel,
  MultiFloorRoomRectangle,
} from '../services/types';
import { downloadFloorplanDossier } from '../services/api';
import { Icon } from './Icon';
import { prefersReducedMotion, useDesign } from '../design';
import { frontageChipText, polygonChipText } from '../services/sheetTruth';
import { isGhostOverlayVisible, patchGhostOverlayDom, sanitizeBlueprintSvg } from './report/svgSanitize';
import {
  applyRoomFocus,
  applyValidationHighlight,
  clearValidationHighlight,
  setSheetRevealState,
  sheetHasRevealPhases,
  startSheetReveal,
} from './report/blueprintReveal';
import type { ValidationHighlightTarget } from '../services/designValidation';
import {
  applyBlueprintViewMode,
  BLUEPRINT_VIEW_MODES,
  type BlueprintViewMode,
} from './report/blueprintViewMode';
import { ECS_DISCLOSURE } from './report/termDisclosures';
import { PlanVerdictChip } from './report/PlanVerdictChip';
import {
  formatProgrammeCounts,
  generatedTypologyMatches,
  getTypologyProfile,
  summariseFloorProgramme,
  resolveProgrammeFloor,
  unitCountForFloor,
} from '../services/typologyProgramme';
import { useSheetGestures } from './blueprint/useSheetGestures';

export interface RoomMeta {
  dotColor: string;
  label: string;
  zone: string;
  isCore?: boolean;
}

const FLOOR_SUFFIX_RE = /_F\d+$/;
const NON_WORD_RE = /\W/g;
const UNDERSCORE_RE = /_/g;

const ROOM_METADATA: Record<string, RoomMeta> = {
  // T1 Residence
  master_bed: { dotColor: '#0284C7', label: 'Master Bedroom', zone: 'SW' },
  living: { dotColor: '#10B981', label: 'Living Room', zone: 'N/NE' },
  kitchen: { dotColor: '#F59E0B', label: 'Kitchen', zone: 'SE' },
  puja: { dotColor: '#EAB308', label: 'Puja Room', zone: 'NE' },
  bath_1: { dotColor: '#06B6D4', label: 'Primary Bath', zone: 'W' },
  bath_2: { dotColor: '#14B8A6', label: 'Common Bath', zone: 'NW' },
  bed_2: { dotColor: '#3B82F6', label: 'Bedroom 2', zone: 'NW' },
  dining: { dotColor: '#F97316', label: 'Dining Area', zone: 'W' },
  stairs: { dotColor: '#8B5CF6', label: 'Staircase Core', zone: 'SW/W', isCore: true },
  balcony: { dotColor: '#10B981', label: 'Covered Balcony', zone: 'NE' },
  study: { dotColor: '#6366F1', label: 'Study / Office', zone: 'NE' },
  utility: { dotColor: '#EC4899', label: 'Utility / Store', zone: 'SE' },
  terrace_wing_b: { dotColor: '#0EA5E9', label: 'Open Terrace / Setback Deck', zone: 'TERRACE' },
  terrace_band: { dotColor: '#0EA5E9', label: 'Open Terrace / Sky Deck', zone: 'TERRACE' },
  terrace: { dotColor: '#0EA5E9', label: 'Open Terrace / Setback Deck', zone: 'TERRACE' },

  // T2 Apartment
  staircase_core: { dotColor: '#8B5CF6', label: 'Common Stair Core', zone: 'CORE', isCore: true },
  lift_core: { dotColor: '#A855F7', label: 'Passenger Lift Core', zone: 'CORE', isCore: true },
  lobby: { dotColor: '#64748B', label: 'Central Lobby', zone: 'CIRC' },
  apt_a_living: { dotColor: '#059669', label: 'Unit A Living', zone: 'NE' },
  apt_a_kitchen: { dotColor: '#D97706', label: 'Unit A Kitchen', zone: 'SE' },
  apt_a_bed: { dotColor: '#0284C7', label: 'Unit A Master Bed', zone: 'SW' },
  apt_a_bath: { dotColor: '#0891B2', label: 'Unit A Bath', zone: 'W' },
  apt_b_living: { dotColor: '#10B981', label: 'Unit B Living', zone: 'NW' },
  apt_b_kitchen: { dotColor: '#F59E0B', label: 'Unit B Kitchen', zone: 'SE' },
  apt_b_bed: { dotColor: '#2563EB', label: 'Unit B Bedroom', zone: 'NW' },
  apt_b_bath: { dotColor: '#06B6D4', label: 'Unit B Bath', zone: 'W' },
  apt_balcony: { dotColor: '#34D399', label: 'Apartment Balcony', zone: 'E' },

  // T3 Complex
  fire_stair_1: { dotColor: '#EF4444', label: 'Fire Stair Core 1', zone: 'CORE', isCore: true },
  fire_stair_2: { dotColor: '#DC2626', label: 'Fire Exit Stair 2', zone: 'CORE', isCore: true },
  lift_bank: { dotColor: '#9333EA', label: 'Dual Lift Bank & Lobby', zone: 'CORE', isCore: true },
  corridor: { dotColor: '#64748B', label: 'Spine Corridor', zone: 'CIRC' },
  commercial_suite_a: { dotColor: '#2563EB', label: 'Commercial Suite A', zone: 'N' },
  commercial_suite_b: { dotColor: '#3B82F6', label: 'Commercial Suite B', zone: 'E' },
  commercial_suite_c: { dotColor: '#60A5FA', label: 'Commercial Suite C', zone: 'S' },
  restroom_block: { dotColor: '#06B6D4', label: 'Public Restrooms', zone: 'W' },
  mep_room: { dotColor: '#F59E0B', label: 'MEP & Service Room', zone: 'NW' },

  // T4 Warehouse
  storage_bay: { dotColor: '#3B82F6', label: 'Clear-Span Storage Bay', zone: 'BAY' },
  loading_dock: { dotColor: '#F97316', label: 'Loading Dock Shutter', zone: 'DOCK' },
  dispatch_buffer: { dotColor: '#EAB308', label: 'Dispatch Buffer', zone: 'BUFFER' },
  staff_amenities: { dotColor: '#14B8A6', label: 'Staff Locker & WC', zone: 'AMENITY' },
  steel_stair: { dotColor: '#8B5CF6', label: 'Industrial Steel Stair', zone: 'CORE', isCore: true },
  mezzanine_office: { dotColor: '#6366F1', label: 'Mezzanine Office', zone: 'OFFICE' },
  conference_room: { dotColor: '#8B5CF6', label: 'Conference Room', zone: 'ADMIN' },
  catwalk: { dotColor: '#94A3B8', label: 'Inspection Catwalk', zone: 'ACCESS' },

  // Canonical ontology IDs emitted by current generations
  t1_stair: { dotColor: 'var(--accent)', label: 'Private Staircase', zone: 'CORE', isCore: true },
  foyer: { dotColor: 'var(--text-2)', label: 'Entry Foyer', zone: 'N' },
  shared_stair: { dotColor: 'var(--accent)', label: 'Shared Staircase Core', zone: 'CORE', isCore: true },
  floor_lobby: { dotColor: 'var(--text-2)', label: 'Floor Distribution Lobby', zone: 'CIRC' },
  unit_living: { dotColor: 'var(--semantic-green)', label: 'Unit Living / Dining', zone: 'N' },
  unit_kitchen: { dotColor: 'var(--semantic-amber)', label: 'Unit Kitchen', zone: 'SE' },
  unit_bed: { dotColor: 'var(--semantic-green)', label: 'Unit Bedroom', zone: 'SW' },
  unit_bath: { dotColor: 'var(--accent)', label: 'Unit Bathroom', zone: 'W' },
  unit_balcony: { dotColor: 'var(--semantic-green)', label: 'Unit Private Balcony', zone: 'N' },
  unit_utility: { dotColor: 'var(--semantic-amber)', label: 'Unit Utility / Dry Balcony', zone: 'SE' },
  primary_stair: { dotColor: 'var(--semantic-red)', label: 'Fire Staircase 1', zone: 'CORE', isCore: true },
  secondary_stair: { dotColor: 'var(--semantic-red)', label: 'Fire Exit Staircase 2', zone: 'CORE', isCore: true },
  lift_lobby: { dotColor: 'var(--accent)', label: 'Elevator Core & Lobby', zone: 'CORE', isCore: true },
  spine_corridor: { dotColor: 'var(--text-2)', label: 'Double-Loaded Spine Corridor', zone: 'CIRC' },
  commercial_suite: { dotColor: 'var(--semantic-green)', label: 'Commercial / Office Suite', zone: 'N' },
  sanitary_block: { dotColor: 'var(--accent)', label: 'Commercial Restroom Block', zone: 'W' },
  dock_bay: { dotColor: 'var(--semantic-amber)', label: 'Loading Dock Shutter Bay', zone: 'DOCK' },
  dispatch: { dotColor: 'var(--text-2)', label: 'Dispatch & Staging Buffer', zone: 'BUFFER' },
  worker_amenity: { dotColor: 'var(--semantic-amber)', label: 'Staff Locker & Sanitary WC', zone: 'AMENITY' },
  admin_office: { dotColor: 'var(--accent)', label: 'Administrative Office Mezzanine', zone: 'OFFICE' },
  conf_room: { dotColor: 'var(--accent)', label: 'Conference / Operations Room', zone: 'ADMIN' },
  ind_stair: { dotColor: 'var(--semantic-red)', label: 'Industrial Fire Egress Stair', zone: 'CORE', isCore: true },
  admin_catwalk: { dotColor: 'var(--text-2)', label: 'Mezzanine Access Catwalk', zone: 'ACCESS' },
};

function resolveRoomMeta(
  roomId: string,
  baseRoomId: string,
  isCore?: boolean,
  isTerraceBand?: boolean,
  isBalcony?: boolean,
  fallbackLabel?: string,
  fallbackZone?: string
): { dotColor: string; label: string; zone: string } {
  const meta = ROOM_METADATA[roomId] || ROOM_METADATA[baseRoomId] || {
    dotColor: isCore ? '#8B5CF6' : (isTerraceBand ? '#0EA5E9' : (isBalcony ? '#10B981' : '#64748B')),
    label: fallbackLabel || roomId,
    zone: fallbackZone || 'GEN',
  };
  const dotColor = isTerraceBand ? '#0EA5E9' : (isBalcony ? '#10B981' : meta.dotColor);
  return {
    dotColor,
    label: meta.label,
    zone: meta.zone,
  };
}

interface BlueprintViewerProps {
  svgString: string;
  svgPaperString?: string;
  placements?: RoomPlacement[];
  plotWidthM?: number;
  plotDepthM?: number;
  multiStorey?: MultiStoreyBuildingModel | null;
  sitePlan?: SitePlanModel | null;
  generationTimestamp?: number;
  generationId?: string;
  storeys?: number;
  isStale?: boolean;
  requestedTypology?: string;
  /** Server-computed plan verdict, rendered verbatim. */
  planVerdict?: string | null;
  floorPlan?: FloorPlanResponse | null;
  exportRequest?: Partial<FloorPlanRequest> | null;
  siteCoordinates?: { latitude: number; longitude: number } | null;
  siteAddress?: string | null;
  /** Active design validation finding highlight overlaid onto real geometry. */
  validationHighlight?: ValidationHighlightTarget | null;
  onClearValidationHighlight?: () => void;
}

export const BlueprintViewer: React.FC<BlueprintViewerProps> = ({
  svgString,
  svgPaperString,
  placements = [],
  plotWidthM,
  plotDepthM,
  multiStorey = null,
  sitePlan = null,
  generationTimestamp,
  generationId,
  storeys,
  isStale = false,
  requestedTypology,
  planVerdict,
  floorPlan = null,
  exportRequest = null,
  siteCoordinates = null,
  siteAddress = null,
  validationHighlight = null,
  onClearValidationHighlight,
}) => {
  const { pushToast } = useDesign();
  const [mode, setMode] = useState<'cad' | 'paper'>('cad');
  const [zoom, setZoom] = useState<number>(1.0);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState<boolean>(false);
  const [isModalOpen, setIsModalOpen] = useState<boolean>(false);
  const [selectedRoomId, setSelectedRoomId] = useState<string | null>(null);
  // Readability without fullscreen: the card opens on the real plan region.
  // The full sheet remains one press away and is what reset/export return to.
  const [viewMode, setViewMode] = useState<BlueprintViewMode>('plan');

  // Site plan and multi-floor view state
  const [viewTab, setViewTab] = useState<'site' | 'floor'>('floor');
  const effectiveSitePlan = sitePlan || multiStorey?.site_plan;

  // Multi-floor state
  const [activeFloorIndex, setActiveFloorIndex] = useState<number>(0);
  const [showGhostOverlay, setShowGhostOverlay] = useState<boolean>(true);
  const [isExportingPdf, setIsExportingPdf] = useState<boolean>(false);

  // Modal zoom and pan state
  const [modalZoom, setModalZoom] = useState<number>(1.0);
  const [modalPan, setModalPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [isModalPanning, setIsModalPanning] = useState<boolean>(false);

  const dragStartRef = useRef<{ x: number; y: number }>({ x: 0, y: 0 });
  const panStartRef = useRef<{ x: number; y: number }>({ x: 0, y: 0 });
  const modalDragStartRef = useRef<{ x: number; y: number }>({ x: 0, y: 0 });
  const modalPanStartRef = useRef<{ x: number; y: number }>({ x: 0, y: 0 });
  const modalPanelRef = useRef<HTMLDivElement | null>(null);

  // A plan is multi-storey ONLY if multiStorey model has > 1 floor, exactly matching report_service.py:2050 (len(ms_floors) > 1)
  const isMultiStorey = Boolean(
    multiStorey &&
    multiStorey.floors &&
    multiStorey.floors.length > 1 &&
    (storeys === undefined || storeys > 1)
  );
  const safeFloorIndex =
    isMultiStorey && multiStorey?.floors && activeFloorIndex < multiStorey.floors.length
      ? activeFloorIndex
      : 0;
  const currentFloor: SingleFloorPlanModel | null = isMultiStorey && multiStorey?.floors
    ? multiStorey.floors[safeFloorIndex] || multiStorey.floors[0]
    : null;

  // Whenever generation identity changes, adjust view state synchronously during render
  // avoiding post-render cascading effects, layout thrashing, or stale frames 
  const currentGenKey = `${generationId ?? ''}_${generationTimestamp ?? ''}_${svgString ?? ''}`;
  const [prevGenKey, setPrevGenKey] = useState<string>(currentGenKey);
  if (currentGenKey !== prevGenKey) {
    setPrevGenKey(currentGenKey);
    setViewTab('floor');
    setActiveFloorIndex(0);
    setSelectedRoomId(null);
    setZoom(1.0);
    setPan({ x: 0, y: 0 });
    setModalZoom(1.0);
    setModalPan({ x: 0, y: 0 });
  }

  // Follow a selected validation finding to its storey sheet without an effect.
  const highlightKey = validationHighlight?.findingId ?? '';
  const [prevHighlightKey, setPrevHighlightKey] = useState<string>(highlightKey);
  if (highlightKey !== prevHighlightKey) {
    setPrevHighlightKey(highlightKey);
    if (validationHighlight) {
      setViewTab('floor');
      if (
        typeof validationHighlight.floorIndex === 'number' &&
        isMultiStorey &&
        multiStorey?.floors &&
        validationHighlight.floorIndex >= 0 &&
        validationHighlight.floorIndex < multiStorey.floors.length
      ) {
        setActiveFloorIndex(validationHighlight.floorIndex);
      }
      if (validationHighlight.roomIds.length === 1) {
        setSelectedRoomId(validationHighlight.roomIds[0]);
      } else {
        setSelectedRoomId(null);
      }
    }
  }

  const activeSvg = useMemo(() => {
    if (viewTab === 'site' && effectiveSitePlan?.svg_site_plan) {
      return effectiveSitePlan.svg_site_plan;
    }
    if (isMultiStorey && currentFloor) {
      return mode === 'paper' && currentFloor.svg_blueprint_paper
        ? currentFloor.svg_blueprint_paper
        : currentFloor.svg_blueprint_cad;
    }
    return mode === 'paper' && svgPaperString ? svgPaperString : svgString;
  }, [viewTab, effectiveSitePlan, isMultiStorey, currentFloor, mode, svgPaperString, svgString]);

  // Derive robust generation key and visible freshness token (Requirement 6)
  const effectiveGenId = generationId ?? (generationTimestamp ? `T${generationTimestamp}` : (svgString ? `${svgString.length}_${svgString.slice(0, 16).replace(NON_WORD_RE, '')}` : 'init'));
  const effectiveStoreys = multiStorey?.total_storeys || storeys || 1;
  const storeysLabel = effectiveStoreys > 1 ? `G+${effectiveStoreys - 1}` : 'G';
  const dimsLabel = `${(plotWidthM || 10).toFixed(1)}x${(plotDepthM || 12).toFixed(1)}m`;
  // Sheet truth: the viewer header carries the same frontage + polygon-hash
  // provenance markers as the drawn sheets (sheetTruth parity with drawing_ir).
  const _prov = (multiStorey?.site_plan?.provenance || sitePlan?.provenance || {}) as Record<string, any>;
  const sheetTruthTail = [
    frontageChipText(_prov.frontage_edge_index, _prov.frontage_source),
    polygonChipText(multiStorey?.plot_polygon || sitePlan?.plot_polygon),
  ].join(' | ');
  const freshnessToken = `${effectiveGenId} | ${dimsLabel} | ${storeysLabel} | ${sheetTruthTail}`;

  // (The per-container keys that used to force a REMOUNT on every ghost toggle
  // are gone with the re-inject: a ghost flip is now an in-place DOM patch, and a
  // sheet switch is chunked, so neither wants React to tear the subtree down.)

  // Sanitize raw SVG and inject paint-order halo style + dynamic ghost overlay styling.
  // The ghost gate itself lives in report/svgSanitize.ts (isGhostOverlayVisible)
  // so the invariant is unit-testable: the F0 anchor core is on every sheet, so
  // the overlay is injected ONLY when the toggle is on AND an upper floor is
  // active. `data-ghost-overlay` mirrors the same boolean in both directions.
  const planFocusSupported = useMemo(() => sheetHasRevealPhases(activeSvg), [activeSvg]);
  const effectiveViewMode: BlueprintViewMode =
    viewMode === 'plan' && !planFocusSupported ? 'sheet' : viewMode;
  const ghostVisible = isGhostOverlayVisible(showGhostOverlay, safeFloorIndex);
  // `sanitizeBlueprintSvg` carries its own two-entry memo (keyed by the source
  // SVG identity), so toggling the ghost overlay between two states it has
  // already rendered costs a map lookup rather than a full re-parse — that
  // re-parse was the largest long task on this surface. This memo still exists
  // for the within-render-reasons: it keeps React from calling into it on every
  // unrelated re-render.
  // Defer modal SVG sanitization until modal is open, avoiding redundant DOMParser passes on every floor/mode switch
  const modalSvg = useMemo(
    () => (isModalOpen ? sanitizeBlueprintSvg(activeSvg, ghostVisible) : ''),
    [isModalOpen, activeSvg, ghostVisible]
  );

  /**
   * GHOST FLIP IS NOT A RE-INJECT (the ghost-flip rule).
   *
   * The overlay's visibility is already decided by a rule inside the injected
   * `<style>` and mirrored by the `data-ghost-overlay` attribute, so a toggle is
   * two DOM writes — see `patchGhostOverlayDom`, which owns the rule text. What
   * made this surface the largest Long Task on the sheet was re-parsing and
   * re-inserting a 1 224-node SVG to change one display rule.
   *
   * The card and the modal hold separate copies, so both are patched. Note what
   * is deliberately NOT here: writing the flip back into React state. The state
   * change that ran this effect already re-rendered, and that render passed the
   * SAME html string for `injectState.ghost` — which React skips — so the patch
   * stands; a fallback write would only cost a second render for nothing.
   */
  const injectedGhostRef = useRef<boolean>(ghostVisible);
  useEffect(() => {
    if (injectedGhostRef.current === ghostVisible) return;
    patchGhostOverlayDom(cardSheetRef.current, ghostVisible);
    patchGhostOverlayDom(modalSheetRef.current, ghostVisible);
    injectedGhostRef.current = ghostVisible;
  }, [ghostVisible]);

  /**
   * Sheet-gated inject (the generation chunker's pattern, reused here).
   *
   * A floor switch or a mode switch replaces the SHEET: the inject re-parses and
   * re-inserts a multi-hundred-node SVG (1 224 nodes on a G+1 dossier), which at
   * 4× CPU throttle was a 130 ms task on a surface that shows nothing else. The
   * chrome that says which floor you are on still switches in the click frame;
   * only the sheet's body waits for an idle slice, behind a placeholder inside the
   * SAME 360 px box the sheet occupies, so nothing below it can move.
   *
   * The gate deliberately EXCLUDES the ghost flag: toggling the ghost overlay is a
   * cosmetic change to the sheet already on screen, and making it flash a
   * placeholder would be a worse trade than the cost it saves. Ghost flips keep
   * their instant, keyed re-inject.
   */
  const cardSheetRef = useRef<HTMLDivElement | null>(null);
  const modalSheetRef = useRef<HTMLDivElement | null>(null);
  const sheetKey = `blueprint-sheet-${effectiveGenId}-${safeFloorIndex}-${mode}`;
  /**
   * The ghost state the CURRENTLY INJECTED html was built with. Part of the same
   * state cell as the sheet, so a sheet switch rebuilds both together.
   */
  const [injectState, setInjectState] = useState<{ sheetKey: string; ghost: boolean }>(() => ({
    sheetKey,
    ghost: ghostVisible,
  }));
  const injectReady = injectState.sheetKey === sheetKey;
  /** The html React is told to hold: the injected sheet with its own ghost state. */
  const renderSvg = useMemo(
    () => sanitizeBlueprintSvg(activeSvg, injectState.ghost),
    [activeSvg, injectState.ghost]
  );
  useEffect(() => {
    if (injectReady) return;
    let cancelled = false;
    const mount = () => {
      if (cancelled) return;
      React.startTransition(() => setInjectState({ sheetKey, ghost: ghostVisible }));
    };
    const hasIdle = typeof window !== 'undefined' && typeof window.requestIdleCallback === 'function';
    const handle = hasIdle
      ? window.requestIdleCallback(mount, { timeout: 300 })
      : window.setTimeout(mount, 32);
    return () => {
      cancelled = true;
      if (hasIdle) window.cancelIdleCallback(handle);
      else clearTimeout(handle);
    };    // `ghostVisible` is read when a sheet is (re)mounted — including it keeps the
    // mount honest without re-running anything while the sheet is unchanged
    // (the early return above covers that).
  }, [sheetKey, injectReady, ghostVisible]);

  /**
   * PROGRESSIVE REVEAL — once per generated plan, in the card only.
   *
   * The sheet's own layer groups are animated by CSS; this effect owns the one
   * switch that starts it. A generation change is a new drawing and deserves
   * the reveal; a floor/mode switch is navigation within a plan the reader has
   * already seen, so later sheets are shown finished (no replay on every tab).
   * The modal always shows the finished sheet: it is a deliberate close read,
   * not the moment of arrival.
   *
   * The cleanup cancels the animationend listener and fallback timer when the
   * sheet is replaced, so no reveal outlives the document it belongs to.
   */
  const revealedGenerationRef = useRef<string | null>(null);
  useLayoutEffect(() => {
    if (!injectReady) return;
    const root = cardSheetRef.current;
    if (!root) return;
    if (!sheetHasRevealPhases(activeSvg)) {
      setSheetRevealState(root, 'off');
      return;
    }
    if (revealedGenerationRef.current === effectiveGenId) {
      // Returning to a floor of the same generation: final drawing, instantly.
      setSheetRevealState(root, 'done');
      return;
    }
    revealedGenerationRef.current = effectiveGenId;
    const reveal = startSheetReveal(root, prefersReducedMotion());
    return () => reveal.cancel();
  }, [injectReady, sheetKey, effectiveGenId, activeSvg]);

  // Derive per-floor room placements for current floor legend.
  // SINGLE SOURCE: the on-sheet room label and the ROOM SCHEDULE both print the
  // CLEAR area (`clear_area_sqm`). The room model's `area_sqm` is the GROSS
  // allocated area, so a chip reading it disagreed with the drawing by ~8%.
  // The legend chip resolves the clear area from the same schedule rows the
  // sheet prints, and formats it to the same one decimal place.
  const generatedProfile = useMemo(
    () => getTypologyProfile(multiStorey?.building_typology),
    [multiStorey?.building_typology]
  );
  const programmeFloor = useMemo(
    () => resolveProgrammeFloor(currentFloor, multiStorey?.floors),
    [currentFloor, multiStorey?.floors]
  );
  const programmeCounts = useMemo(
    () => summariseFloorProgramme(programmeFloor),
    [programmeFloor]
  );
  const programmeText = useMemo(
    () => formatProgrammeCounts(programmeCounts),
    [programmeCounts]
  );
  const storeyCount = multiStorey?.total_storeys || storeys || 1;
  const generatedGfa = multiStorey?.total_built_up_area_sqm || 0;
  const generatedUnitCount = unitCountForFloor(programmeFloor);
  const typologyMismatch = Boolean(
    multiStorey && requestedTypology && !generatedTypologyMatches(multiStorey, requestedTypology)
  );
  const floorRoomMap = useMemo(() => {
    const map = new Map<string, MultiFloorRoomRectangle>();
    if (currentFloor?.rooms) {
      for (const room of currentFloor.rooms) {
        map.set(room.room_id, room);
      }
    }
    return map;
  }, [currentFloor]);
  const selectedRoom = selectedRoomId ? floorRoomMap.get(selectedRoomId) || null : null;
  // A new floor is a new room set: an id that only existed on the previous
  // plate must not highlight or open the inspector.  Derived during render so
  // the viewer never needs an effect just to clear state.
  // Single-storey plans have no `currentFloor` (the sheet is driven by
  // `placements`), so a chip selection would otherwise be inert. The placement
  // list is still authoritative for which ids exist on this sheet; accepting an
  // id from it enables the same fill highlight without inventing room fields.
  const activeRoomId = selectedRoom
    ? selectedRoomId
    : !isMultiStorey && selectedRoomId && placements.some((p) => p.room_id === selectedRoomId)
      ? selectedRoomId
      : null;

  /**
   * ROOM FOCUS — the legend chip and the drawing are one selection.
   *
   * The server-authored fills carry their room id (presentation metadata), so
   * the selected room's fill brightens and the other fills recede. Nothing is
   * redrawn and no outline is invented: walls, openings and dimensions remain
   * the solver's geometry at their original coordinates. The card and the
   * modal hold separate copies of the sheet, so both are updated.
   */
  const highlightMatchesActiveFloor = Boolean(
    validationHighlight &&
      viewTab === 'floor' &&
      (validationHighlight.floorIndex == null ||
        !isMultiStorey ||
        validationHighlight.floorIndex === safeFloorIndex),
  );

  useLayoutEffect(() => {
    if (!injectReady) return;
    const root = cardSheetRef.current;
    if (highlightMatchesActiveFloor && validationHighlight) {
      applyRoomFocus(root, null);
      applyValidationHighlight(root, validationHighlight);
    } else {
      clearValidationHighlight(root);
      applyRoomFocus(root, activeRoomId);
    }
  }, [injectReady, sheetKey, activeRoomId, validationHighlight, highlightMatchesActiveFloor]);
  useLayoutEffect(() => {
    if (!isModalOpen) return;
    const root = modalSheetRef.current;
    if (highlightMatchesActiveFloor && validationHighlight) {
      applyRoomFocus(root, null);
      applyValidationHighlight(root, validationHighlight);
    } else {
      clearValidationHighlight(root);
      applyRoomFocus(root, activeRoomId);
    }
  }, [isModalOpen, activeRoomId, sheetKey, validationHighlight, highlightMatchesActiveFloor]);

  /**
   * FRAMING — a presentation-only viewBox change on the injected sheet.
   *
   * Switching modes never re-injects, re-solves or re-animates: the card and
   * modal each get the same real SVG already on screen, with the viewBox set
   * from its own groups' bounding boxes. Geometry, room focus, the reveal
   * state and the authoritative verdict markup are untouched. The modal is
   * mounted separately, so it receives the mode again when it opens.
   */
  useLayoutEffect(() => {
    if (!injectReady) return;
    applyBlueprintViewMode(cardSheetRef.current, effectiveViewMode);
  }, [injectReady, sheetKey, effectiveViewMode]);
  useLayoutEffect(() => {
    if (!isModalOpen) return;
    applyBlueprintViewMode(modalSheetRef.current, effectiveViewMode);
  }, [isModalOpen, sheetKey, effectiveViewMode]);

  /**
   * Fullscreen opens at a READABLE scale, not fit-to-page.
   *
   * The sheet is a tall portrait artifact (e.g. 495 × 1386): fitting it to the
   * modal's height rendered 7 pt dimensions at ~3 px. The dialog now opens
   * top-aligned (transform-origin: top center) at the zoom that makes the sheet
   * as wide as the available canvas, capped at 3.5×, with a 2× floor on phones.
   * Reset still returns to the whole sheet at 100%; this only chooses a better
   * first view for reading. It runs before paint, so there is no zoom animation
   * on open and no camera-style disorientation.
   */
  useEffect(() => {
    if (!isModalOpen) return;
    const rafId = requestAnimationFrame(() => {
      const canvas = modalCanvasRef.current;
      const sheet = modalSheetRef.current;
      const svg = sheet?.querySelector('svg');
      if (!canvas || !svg) return;
      const viewBox = svg.viewBox?.baseVal;
      const intrinsicW = viewBox?.width || svg.width.baseVal.value || 495;
      const intrinsicH = viewBox?.height || svg.height.baseVal.value || 1386;
      if (!(intrinsicW > 0) || !(intrinsicH > 0)) return;
      const pad = 48;
      if (effectiveViewMode !== 'sheet') {
        // Plan Focus / Fit Width already frame the readable area; an extra
        // opening zoom would crop it again. Reset only the transform.
        setModalZoom(1);
        setModalPan({ x: 0, y: 0 });
        return;
      }
      const baseScale = Math.min(
        Math.max(1, canvas.clientWidth - pad) / intrinsicW,
        Math.max(1, canvas.clientHeight - pad) / intrinsicH
      );
      const targetWidth = Math.min(Math.max(1, canvas.clientWidth - 32), 720);
      const readableZoom = targetWidth / Math.max(1, intrinsicW * baseScale);
      setModalZoom(Number(Math.min(3.5, Math.max(2, readableZoom)).toFixed(2)));
      setModalPan({ x: 0, y: 0 });
    });
    return () => cancelAnimationFrame(rafId);
  }, [isModalOpen, sheetKey, mode, safeFloorIndex, effectiveViewMode]);

  const selectedRoomWindows = useMemo(() => {
    const rid = selectedRoom?.room_id;
    if (!rid || !currentFloor?.windows?.length) return [];
    return currentFloor.windows.filter((window) => window.room_id === rid);
  }, [currentFloor, selectedRoom?.room_id]);

  const selectedRoomDoors = useMemo(() => {
    const rid = selectedRoom?.room_id;
    if (!rid || !currentFloor?.doors?.length) return [];
    return currentFloor.doors.filter(
      (door) => door.from_room === rid || door.to_room === rid
    );
  }, [currentFloor, selectedRoom?.room_id]);

  const selectedRoomShafts = useMemo(() => {
    const rid = selectedRoom?.room_id;
    if (!rid || !multiStorey?.duct_shafts?.length) return [];
    return multiStorey.duct_shafts.filter((shaft) =>
      shaft.servicing_rooms.includes(rid)
    );
  }, [multiStorey, selectedRoom?.room_id]);

  const selectedRoomFurniture = selectedRoom?.furniture || [];
  const selectedRoomFurnitureOk = selectedRoomFurniture.length > 0 &&
    selectedRoomFurniture.every((item) => item.is_satisfied);
  const selectedRoomVentilation = selectedRoomWindows.length > 0
    ? `${selectedRoomWindows.length} opening${selectedRoomWindows.length === 1 ? '' : 's'}`
    : selectedRoomShafts.length > 0
      ? `${selectedRoomShafts.length} mechanical shaft${selectedRoomShafts.length === 1 ? '' : 's'}`
      : 'No opening / shaft';

  const currentPlacements = useMemo(() => {
    const schedule = (currentFloor?.room_schedule ?? []) as Array<Record<string, unknown>>;
    const clearByRoom = new Map<string, number>();
    const clearByBaseRoom = new Map<string, number>();
    for (const row of schedule) {
      const id = typeof row.room_id === 'string' ? row.room_id : null;
      const clear = Number(row.clear_area_sqm ?? row.area_sqm);
      if (id && Number.isFinite(clear) && clear > 0) {
        clearByRoom.set(id, clear);
        const base = id.replace(FLOOR_SUFFIX_RE, '');
        if (!clearByBaseRoom.has(base)) clearByBaseRoom.set(base, clear);
      }
    }
    const clearAreaFor = (roomId: string, fallback: number | undefined): number | undefined => {
      const direct = clearByRoom.get(roomId);
      if (direct !== undefined) return direct;
      const base = roomId.replace(FLOOR_SUFFIX_RE, '');
      const baseMatch = clearByBaseRoom.get(base);
      if (baseMatch !== undefined) return baseMatch;
      return fallback;
    };
    if (isMultiStorey && currentFloor && currentFloor.rooms && currentFloor.rooms.length > 0) {
      return currentFloor.rooms.map((r) => ({
        room_id: r.room_id,
        room_name: r.room_name,
        zone: r.zone,
        is_core: Boolean(r.is_vertical_core),
        area_sqm: clearAreaFor(r.room_id, r.area_sqm),
      }));
    }
    return placements.map((p) => ({
      room_id: p.room_id,
      room_name: p.room_name,
      zone: p.zone,
      is_core: p.room_id === 'stairs' || p.room_id.includes('stair') || p.room_id.includes('lift'),
      area_sqm: clearAreaFor(p.room_id, p.area_sqm),
    }));
  }, [isMultiStorey, currentFloor, placements]);

  const placementAreaMap = useMemo(() => {
    const map = new Map<string, number | undefined>();
    for (const p of currentPlacements) {
      map.set(p.room_id, p.area_sqm);
    }
    return map;
  }, [currentPlacements]);

  const selectedRoomClearArea = selectedRoom?.room_id ? placementAreaMap.get(selectedRoom.room_id) : undefined;

  const roomChips = useMemo(() => {
    return currentPlacements.map((p) => {
      const baseRoomId = p.room_id.replace(FLOOR_SUFFIX_RE, '');
      const isTerraceBand = baseRoomId === 'terrace_band' || baseRoomId.includes('terrace') || (p as { zone_category?: string }).zone_category === 'terrace';
      const isBalcony = baseRoomId === 'balcony' || baseRoomId === 'apt_balcony';

      const meta = resolveRoomMeta(
        p.room_id,
        baseRoomId,
        p.is_core,
        isTerraceBand,
        isBalcony,
        p.room_name,
        p.zone
      );
      const chipDotColor = meta.dotColor;
      const chipLabel = isTerraceBand ? 'Open Terrace / Sky Deck' : (isBalcony ? 'Covered Balcony' : (meta.label || p.room_name));
      const chipZone = isTerraceBand ? 'TERRACE' : (isBalcony ? (p.zone || 'NE') : (meta.zone || p.zone));

      return {
        roomId: p.room_id,
        isCore: p.is_core,
        isTerraceBand,
        areaSqm: p.area_sqm,
        chipDotColor,
        chipLabel,
        chipZone,
      };
    });
  }, [currentPlacements]);

  const interiorWedgeZones = useMemo(
    () => effectiveSitePlan?.wedge_zones?.filter((w) => w.is_interior_side) ?? [],
    [effectiveSitePlan?.wedge_zones]
  );

  const handleZoomIn = () => setZoom((z) => Math.min(2.5, +(z + 0.25).toFixed(2)));
  // 100% is the authored, container-fitted sheet. Shrinking below the fitted
  // size only made dimension text illegible; the overview is already "fit".
  const handleZoomOut = () => setZoom((z) => Math.max(1.0, +(z - 0.25).toFixed(2)));

  /**
   * One switch for both surfaces. A framing change is a new view of the same
   * sheet, so the pan/zoom transform is reset rather than carried over from a
   * different crop; that also makes every mode's result predictable. The
   * reveal is not touched (it belongs to the generation, not the framing).
   */
  const changeViewMode = (next: BlueprintViewMode) => {
    if (next === 'plan' && !planFocusSupported) return;
    setViewMode(next);
    setZoom(1.0);
    setPan({ x: 0, y: 0 });
    setModalZoom(1.0);
    setModalPan({ x: 0, y: 0 });
  };

  // Reset is explicitly a reset to the FULL SHEET: the whole drawing, whole
  // title block, whole verdict stamp, at 100%, with no pan.
  const handleReset = () => {
    setViewMode('sheet');
    setZoom(1.0);
    setPan({ x: 0, y: 0 });
  };

  const handleModalZoomIn = () => setModalZoom((z) => Math.min(3.5, +(z + 0.25).toFixed(2)));
  const handleModalZoomOut = () => setModalZoom((z) => Math.max(0.5, +(z - 0.25).toFixed(2)));
  const handleModalReset = () => {
    setViewMode('sheet');
    setModalZoom(1.0);
    setModalPan({ x: 0, y: 0 });
  };

  /**
   * Keyboard control for the sheet viewport: +/- zoom, 0 returns to fit, arrows
   * pan. It is scoped to the focused canvas (not a global shortcut), so typing
   * elsewhere in the report is untouched and the map's own M/R/T keys never
   * fire from here.
   */
  const handleSheetKeyDown = (
    e: React.KeyboardEvent<HTMLDivElement>,
    modal: boolean
  ) => {
    const key = e.key;
    if (key === '+' || key === '=') {
      e.preventDefault();
      if (modal) handleModalZoomIn();
      else handleZoomIn();
      return;
    }
    if (key === '-' || key === '_') {
      e.preventDefault();
      if (modal) handleModalZoomOut();
      else handleZoomOut();
      return;
    }
    if (key === '0') {
      e.preventDefault();
      if (modal) handleModalReset();
      else handleReset();
      return;
    }
    if (key === '1' || key === '2' || key === '3') {
      const next: BlueprintViewMode = key === '1' ? 'sheet' : key === '2' ? 'plan' : 'width';
      if (next === 'plan' && !planFocusSupported) return;
      e.preventDefault();
      changeViewMode(next);
      return;
    }
    if (key === 'ArrowLeft' || key === 'ArrowRight' || key === 'ArrowUp' || key === 'ArrowDown') {
      e.preventDefault();
      const step = e.shiftKey ? 96 : 24;
      const dx = key === 'ArrowLeft' ? -step : key === 'ArrowRight' ? step : 0;
      const dy = key === 'ArrowUp' ? -step : key === 'ArrowDown' ? step : 0;
      if (modal) {
        setModalPan((p) => ({ x: p.x + dx, y: p.y + dy }));
      } else {
        setPan((p) => ({ x: p.x + dx, y: p.y + dy }));
      }
    }
  };

  const handleDownloadSvg = () => {
    if (isStale) return;
    const svgContent = modalSvg || sanitizeBlueprintSvg(activeSvg, ghostVisible);
    if (!svgContent) return;
    const blob = new Blob([svgContent], { type: 'image/svg+xml;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    const floorTag = isMultiStorey && currentFloor ? `_${currentFloor.floor_name.replace(/\s+/g, '_')}` : '';
    const cleanGen = effectiveGenId.replace(/[^a-zA-Z0-9_-]/g, '');
    const wStr = (plotWidthM || 10).toFixed(1);
    const dStr = (plotDepthM || 12).toFixed(1);
    link.download = `BuildWise_Blueprint_${cleanGen}${floorTag}_${wStr}x${dStr}m.svg`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const handleExportPdf = async () => {
    if (isStale) return;
    try {
      setIsExportingPdf(true);
      const snapshot = floorPlan?.params_snapshot;
      const effectiveMulti = multiStorey ?? floorPlan?.multi_storey ?? null;
      const payload: Record<string, any> = {
        plot_width_m: exportRequest?.plot_width_m ?? snapshot?.plot_width_m ?? plotWidthM ?? (effectiveMulti?.plot_width_m ?? 12.0),
        plot_depth_m: exportRequest?.plot_depth_m ?? snapshot?.plot_depth_m ?? plotDepthM ?? (effectiveMulti?.plot_depth_m ?? 15.0),
        floors: exportRequest?.floors ?? snapshot?.floors ?? (effectiveMulti ? effectiveMulti.total_storeys : (storeys || 1)),
        building_typology: exportRequest?.building_typology ?? snapshot?.building_typology ?? (effectiveMulti ? effectiveMulti.building_typology : (requestedTypology || 'residential_single')),
        required_rooms: exportRequest?.required_rooms ?? snapshot?.required_rooms,
        ground_coverage_ratio: exportRequest?.ground_coverage_ratio ?? snapshot?.ground_coverage_ratio,
        vastu_strictness: exportRequest?.vastu_strictness ?? snapshot?.vastu_strictness,
        built_up_area_sqft: exportRequest?.built_up_area_sqft ?? snapshot?.built_up_area_sqft,
        quality_grade: exportRequest?.quality_grade ?? snapshot?.quality_grade,
        client_notes: exportRequest?.client_notes ?? snapshot?.client_notes,
        plot_polygon: exportRequest?.plot_polygon ?? snapshot?.plot_polygon,
        terrace_bands: exportRequest?.terrace_bands ?? snapshot?.terrace_bands,
        floor_plate_masks: exportRequest?.floor_plate_masks ?? snapshot?.floor_plate_masks,
        design_intent: exportRequest?.design_intent ?? snapshot?.design_intent,
        include_service_layer: exportRequest?.include_service_layer ?? snapshot?.include_service_layer,
        include_structural_sheet: exportRequest?.include_structural_sheet ?? snapshot?.include_structural_sheet,
        selected_scheme_id: exportRequest?.selected_scheme_id ?? snapshot?.selected_scheme_id ?? floorPlan?.selected_scheme_id,
        partition_variant: exportRequest?.partition_variant ?? snapshot?.partition_variant,
        units_per_floor: exportRequest?.units_per_floor ?? snapshot?.units_per_floor,
        seed: floorPlan?.seed ?? effectiveMulti?.seed,
        latitude: siteCoordinates?.latitude,
        longitude: siteCoordinates?.longitude,
        formatted_address: siteAddress ?? undefined,
      };
      if (effectiveMulti) {
        payload.multi_storey = effectiveMulti;
      }
      if (floorPlan) {
        payload.exported_plan = floorPlan;
      }
      await downloadFloorplanDossier(payload);
    } catch (error) {
      console.error('Error exporting PDF dossier:', error);
      pushToast({ message: 'Failed to export PDF dossier. Please try again.', tone: 'critical' });
    } finally {
      setIsExportingPdf(false);
    }
  };

  /**
   * Fullscreen sheet dialog: focus enters, stays inside, and returns.
   *
   * The modal is the viewer's one deliberate close-read surface, so it gets
   * real dialog semantics: initial focus on Close, a Tab/Shift+Tab trap across
   * its controls, Escape to dismiss, background scroll locked while open, and
   * focus restored to the trigger on close. The listener and animation frame
   * are cleaned up; no focus handler survives the dialog.
   */
  useEffect(() => {
    if (!isModalOpen) return;
    const panel = modalPanelRef.current;
    const previousFocus =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const focusables = () =>
      Array.from(
        panel?.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        ) || []
      ).filter((el) => el.getClientRects().length > 0);

    const frame = window.requestAnimationFrame(() => {
      const closes = Array.from(
        panel?.querySelectorAll<HTMLElement>('[data-blueprint-modal-close]') || []
      ).filter((el) => el.getClientRects().length > 0);
      (closes[0] || focusables()[0] || panel)?.focus();
    });

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        setIsModalOpen(false);
        return;
      }
      if (e.key !== 'Tab') return;
      const items = focusables();
      if (items.length === 0) {
        e.preventDefault();
        panel?.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || !panel?.contains(active))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (active === last || !panel?.contains(active))) {
        e.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      window.cancelAnimationFrame(frame);
      document.removeEventListener('keydown', handleKeyDown);
      document.body.style.overflow = previousOverflow;
      previousFocus?.focus?.();
    };
  }, [isModalOpen]);

  // Card pan listeners
  const handleMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    setIsPanning(true);
    dragMovedRef.current = false;
    dragStartRef.current = { x: e.clientX, y: e.clientY };
    panStartRef.current = { ...pan };
  };

  const handleMouseMove = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      if (!isPanning) return;
      dragMovedRef.current = true;
      const dx = e.clientX - dragStartRef.current.x;
      const dy = e.clientY - dragStartRef.current.y;
      setPan({
        x: panStartRef.current.x + dx,
        y: panStartRef.current.y + dy,
      });
    },
    [isPanning]
  );

  const handleMouseUp = () => setIsPanning(false);

  /* ---------- sheet gestures (touch pan/pinch; fixed-fidelity artifact) ---------- */
  const dragMovedRef = useRef<boolean>(false);
  const cardCanvasRef = useRef<HTMLDivElement>(null);
  const modalCanvasRef = useRef<HTMLDivElement>(null);

  const cardGestures = useSheetGestures({
    getPan: () => pan,
    setPan,
    getZoom: () => zoom,
    setZoom,
    minZoom: 1.0,
    maxZoom: 2.5,
    onDoubleTap: () => setZoom((z) => (z > 1.5 ? 1.0 : Math.min(2.5, z + 0.5))),
  });
  const modalGestures = useSheetGestures({
    getPan: () => modalPan,
    setPan: setModalPan,
    getZoom: () => modalZoom,
    setZoom: setModalZoom,
    minZoom: 0.5,
    maxZoom: 3.5,
    onDoubleTap: () => setModalZoom((z) => (z > 1.5 ? 1.0 : Math.min(3.5, z + 0.5))),
  });

  // ctrl/cmd + wheel (trackpad pinch) zooms the sheet without hijacking page
  // scroll: plain wheel keeps scrolling the surrounding report.
  useEffect(() => {
    const el = cardCanvasRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      setZoom((z) => Number(Math.min(2.5, Math.max(1.0, z * (e.deltaY < 0 ? 1.12 : 1 / 1.12))).toFixed(2)));
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, []);
  useEffect(() => {
    const el = modalCanvasRef.current;
    if (!el || !isModalOpen) return;
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      setModalZoom((z) => Number(Math.min(3.5, Math.max(0.5, z * (e.deltaY < 0 ? 1.12 : 1 / 1.12))).toFixed(2)));
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [isModalOpen]);

  // Modal pan listeners
  const handleModalMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    setIsModalPanning(true);
    modalDragStartRef.current = { x: e.clientX, y: e.clientY };
    modalPanStartRef.current = { ...modalPan };
  };

  const handleModalMouseMove = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      if (!isModalPanning) return;
      const dx = e.clientX - modalDragStartRef.current.x;
      const dy = e.clientY - modalDragStartRef.current.y;
      setModalPan({
        x: modalPanStartRef.current.x + dx,
        y: modalPanStartRef.current.y + dy,
      });
    },
    [isModalPanning]
  );

  const handleModalMouseUp = () => setIsModalPanning(false);

  /**
   * The same three framing modes on both surfaces. `Sheet` is the whole
   * drawing (and therefore the reset target); `Plan` crops to the plan layers;
   * `Width` fills the viewer with the sheet width. The pressed state is the
   * EFFECTIVE mode, so a sheet without plan layers reads `Full Sheet` rather
   * than claiming a crop it could not apply.
   */
  const viewModeHint =
    effectiveViewMode === 'sheet'
      ? 'Whole sheet, including title block and stamp'
      : effectiveViewMode === 'plan'
        ? 'Plan region; title block stays outside the crop'
        : 'Width fills the viewer; top-aligned, pan for the rest';
  const renderViewModeSwitcher = (isModal: boolean = false) => (
    <div
      data-testid={isModal ? 'blueprint-modal-view-modes' : 'blueprint-view-modes'}
      role="group"
      aria-label="Drawing framing"
      className="flex items-center bg-[var(--fill)] rounded-[10px] p-[2px] sm:p-[3px] bw-segmented-track shrink-0"
    >
      {BLUEPRINT_VIEW_MODES.map((option) => {
        const unavailable = option.id === 'plan' && !planFocusSupported;
        const active = effectiveViewMode === option.id;
        return (
          <button
            key={option.id}
            type="button"
            data-testid={`view-mode-${option.id}`}
            data-bw-view-mode={option.id}
            aria-pressed={active}
            aria-label={`${option.label}: ${option.hint}`}
            disabled={unavailable}
            title={unavailable ? 'This sheet has no addressable plan layers to focus' : `${option.label} — ${option.hint}`}
            onClick={() => changeViewMode(option.id)}
            className={`bw-touch-target h-7 sm:h-8 px-2 sm:px-2.5 rounded-[8px] text-[10px] sm:text-[11px] font-semibold transition-colors duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50 disabled:opacity-40 disabled:cursor-not-allowed ${active
                ? 'bg-[var(--segmented-active-bg)] text-[var(--segmented-active-label)] bw-segmented-active-shadow cursor-default'
                : 'text-[var(--text-1)] cursor-pointer active:scale-[0.97]'
              }`}
          >
            {isModal ? option.label : option.short}
          </button>
        );
      })}
    </div>
  );

  // Render floor switcher tab bar (including Site Plan tab when available)
  const renderFloorSwitcher = (isModal: boolean = false) => {
    const hasSitePlan = Boolean(effectiveSitePlan?.svg_site_plan);
    const hasMultipleFloors = Boolean(isMultiStorey && multiStorey?.floors && multiStorey.floors.length > 1);

    if (!hasSitePlan && !hasMultipleFloors) {
      return null;
    }

    const floorsList = multiStorey?.floors || [
      {
        floor_index: 0,
        floor_name: 'Ground Floor (G)',
        built_up_area_sqm: 0,
        carpet_area_sqm: 0,
        rooms: [],
        doors: [],
        windows: [],
        circulation_status: 'connected' as const,
        vastu_score_pct: null,
        vastu_compliance_pct: null,
        plumbing_stack_alignment_pct: null,
        svg_blueprint_cad: svgString,
        svg_blueprint_paper: svgPaperString || svgString,
        envelope: { x: 0, y: 0, width: plotWidthM || 10, depth: plotDepthM || 12, area_sqm: 120 }
      }
    ];

    return (
      <div
        className={`flex items-center gap-1.5 overflow-x-auto py-1.5 px-2.5 sm:px-3.5 border-b border-[var(--hairline)] ${isModal ? 'bg-[var(--fill)]/40' : 'bg-[var(--fill)]/20'
          } overscroll-x-contain touch-pan-x [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden`}
      >
        <div className="flex items-center gap-1 mr-1 text-[10px] sm:text-[11px] font-semibold uppercase tracking-wider text-[var(--text-3)] shrink-0 select-none">
          <Icon name="layers" size={13} className="text-[var(--accent-ink)]" />
          <span>Views:</span>
        </div>

        {/* Dedicated Sheet 10.SP (Site Plan & Cadastral Survey) */}
        {hasSitePlan && (
          <button
            type="button"
            data-testid="tab-site-plan"
            aria-pressed={viewTab === 'site'}
            onClick={() => setViewTab('site')}
            className={`px-2.5 sm:px-3 py-1 sm:py-1.5 rounded-[5px] text-[11px] sm:text-[12px] transition-colors flex items-center gap-1.5 shrink-0 cursor-pointer ${viewTab === 'site'
                ? 'bg-[var(--accent)] text-[var(--accent-fg)] shadow-xs font-semibold'
                : 'bg-[var(--fill)] text-[var(--text-1)] hover:text-[var(--text-1)] hover:bg-[var(--fill-hover)] font-medium'
              }`}
          >
            <Icon name="compass" size={13} />
            <span>Site Plan</span>
            <span
              className={`text-[9px] px-1.5 py-0.2 rounded-[3px] font-bold uppercase tracking-wider ${viewTab === 'site' ? 'bg-[var(--accent-badge-bg)] text-[var(--accent-fg)]' : 'bg-[var(--accent-tint)] text-[var(--accent-ink)]'
                }`}
            >
              10.SP
            </span>
          </button>
        )}

        {/* Storey Floor Plates */}
        {floorsList.map((fl, idx) => {
          if (!hasMultipleFloors && !hasSitePlan) return null;
          const isActive = viewTab === 'floor' && safeFloorIndex === idx;
          const elevation = (fl.floor_index * 3.0).toFixed(1);
          const isGround = fl.floor_index === 0;
          const plateComp = (fl as any).plate_composition || '';
          const tabLabel = plateComp
            ? `${fl.floor_name || `Floor ${fl.floor_index}`}: ${plateComp}`
            : (fl.floor_name || `Floor ${fl.floor_index}`);
          return (
            <button
              key={fl.floor_index}
              type="button"
              data-testid={`tab-floor-${fl.floor_index}`}
              aria-pressed={isActive}
              onClick={() => {
                setViewTab('floor');
                setActiveFloorIndex(idx);
              }}
              className={`px-2.5 sm:px-3 py-1 sm:py-1.5 rounded-[5px] text-[11px] sm:text-[12px] transition-colors flex items-center gap-1.5 shrink-0 cursor-pointer ${isActive
                  ? 'bg-[var(--accent)] text-[var(--accent-fg)] shadow-xs font-semibold'
                  : 'bg-[var(--fill)] text-[var(--text-2)] hover:text-[var(--text-1)] hover:bg-[var(--fill-hover)] font-medium'
                }`}
            >
              <span>{tabLabel}</span>
              <span
                className={`text-[10px] px-1.5 py-0.2 rounded-[3px] font-mono ${isActive ? 'bg-[var(--accent-badge-bg)] text-[var(--accent-fg)]' : 'bg-black/5 dark:bg-white/10 text-[var(--text-1)]'
                  }`}
              >
                +{elevation}m
              </span>
              {isGround && (
                <span
                  className={`text-[9px] px-1.5 py-0.2 rounded font-bold uppercase tracking-wider ${isActive ? 'bg-amber-400 text-amber-950' : 'bg-amber-500/15 text-[var(--semantic-amber-ink)]'
                    }`}
                >
                  Anchor
                </span>
              )}
            </button>
          );
        })}
      </div>
    );
  };

  return (
    <div
      id="blueprint-viewer-container"
      className="flex flex-col w-full min-w-0 rounded-[12px] bg-[var(--card-bg-subtle)] border border-[var(--hairline)] shadow-sm overflow-hidden @container"
    >
      {/* 1. Header: title + visible freshness token + CAD/Storey chip */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1.5 sm:gap-2 px-3 sm:px-3.5 py-2 sm:py-2.5 border-b border-[var(--hairline)]">
        <div className="flex items-center justify-between sm:justify-start gap-2 min-w-0 w-full sm:w-auto">
          <div className="flex items-center gap-2 min-w-0">
            <Icon name="blueprint" size={15} className="text-[var(--accent-ink)] shrink-0" />
            <h3 className="text-[13px] sm:text-[15px] font-semibold text-[var(--text-1)] tracking-tight truncate">
              {isMultiStorey && currentFloor ? `${currentFloor.floor_name}` : 'Architectural Blueprint'}
            </h3>
          </div>
          <div className="flex items-center gap-1 shrink-0 sm:hidden">
            {isMultiStorey && currentFloor && (
              <span className="font-mono text-[10px] font-semibold text-[var(--accent-ink)] bg-[var(--accent-tint)] px-1.5 py-0.5 rounded-[6px] whitespace-nowrap">
                +{(currentFloor.floor_index * 3.0).toFixed(1)}m
              </span>
            )}
            <span className="text-[10px] font-semibold text-[var(--accent-ink)] bg-[var(--accent-tint)] px-1.5 py-0.5 rounded-[6px] uppercase tracking-wider whitespace-nowrap">
              {isMultiStorey ? `${multiStorey?.total_storeys}F CAD` : 'CAD 2D'}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-1.5 flex-wrap w-full sm:w-auto min-w-0">
          {/* Refusal: a withheld certificate is a header fact, not a detail
              buried in the QA panel.  The plan is still drawn and exported;
              the chip makes sure it is never mistaken for certified. */}
          <PlanVerdictChip
            verdict={planVerdict}
            isValid={multiStorey?.mathematical_certificate?.is_valid}
            gateStatus={multiStorey?.validation_gate?.overall_status}
          />
          {isStale && (
            <span
              data-testid="stale-plan-chip"
              title="Parameters have changed since this blueprint was generated. Please regenerate."
              className="font-mono text-[10px] sm:text-[11px] font-semibold text-amber-800 dark:text-amber-200 bg-amber-500/20 border border-amber-500/40 px-2 py-0.5 rounded-[6px] whitespace-nowrap flex items-center gap-1.5 select-none shadow-xs"
            >
              <Icon name="alert-triangle" size={12} className="text-[var(--semantic-amber-ink)] shrink-0" />
              <span>Parameters changed - regenerate</span>
            </span>
          )}
          <span
            data-testid="blueprint-freshness-token"
            title={`Blueprint Generation Freshness Token (${freshnessToken})`}
            className="font-mono text-[10px] sm:text-[11px] font-semibold text-[var(--accent-ink)] bg-[var(--accent-tint)] px-2 py-0.5 rounded-[6px] border border-[var(--accent)]/20 max-w-full truncate"
          >
            {freshnessToken}
          </span>
          {isMultiStorey && currentFloor && (
            <span className="hidden sm:inline-block font-mono text-[11px] font-semibold text-[var(--accent-ink)] bg-[var(--accent-tint)] px-2 py-0.5 rounded-[6px] whitespace-nowrap">
              +{(currentFloor.floor_index * 3.0).toFixed(1)}m LVL
            </span>
          )}
          <span className="hidden sm:inline-block text-[10px] font-semibold text-[var(--accent-ink)] bg-[var(--accent-tint)] px-1.5 py-0.5 rounded-[6px] uppercase tracking-wider whitespace-nowrap">
            {isMultiStorey ? `${multiStorey?.total_storeys}F CAD` : 'CAD 2D'}
          </span>
        </div>
      </div>

      {/* 2. Generated programme provenance: the blueprint states what it is a
          blueprint OF, not just which parameters were on screen. */}
      {multiStorey && (
        <div
          data-testid="generated-typology-strip"
          className="flex flex-col gap-1 px-3 sm:px-3.5 py-2 border-b border-[var(--hairline)] bg-[var(--surface-secondary)]"
        >
          <div className="flex items-center gap-1.5 flex-wrap min-w-0 text-[11px]">
            <span className="font-semibold uppercase tracking-wider text-[var(--text-3)] shrink-0">
              Generated as
            </span>
            <span
              data-testid="generated-typology-badge"
              className="px-2 py-0.5 rounded-[6px] font-mono font-bold text-[10px] bg-[var(--text-1)] text-[var(--bg-page)] tracking-tight select-none"
            >
              {generatedProfile.shortCode}
            </span>
            <span
              data-testid="generated-typology-label"
              className="font-semibold text-[var(--text-1)] truncate"
            >
              {generatedProfile.label}
            </span>
            <span className="text-[10px] text-[var(--text-2)] font-medium">
              {generatedProfile.useClass} · {generatedProfile.occupancy}
            </span>
            {typologyMismatch && (
              <span
                data-testid="generated-typology-mismatch"
                className="px-1.5 py-0.5 rounded-[6px] text-[9px] font-bold uppercase tracking-wider bg-amber-500/20 text-[var(--semantic-amber-ink)] border border-amber-500/40"
              >
                Request now says {getTypologyProfile(requestedTypology).shortCode}
              </span>
            )}
          </div>
          <div className="flex items-center gap-x-2 gap-y-0.5 flex-wrap text-[10px] text-[var(--text-2)] min-w-0">
            <span className="font-mono font-semibold text-[var(--text-1)]">
              {storeyCount <= 1 ? 'G (1 level)' : `G+${storeyCount - 1} (${storeyCount} levels)`}
            </span>
            {generatedGfa > 0 && (
              <span className="font-mono">{generatedGfa.toFixed(1)} m² GFA</span>
            )}
            {generatedUnitCount > 0 && (
              <span>
                {generatedUnitCount} unit{generatedUnitCount === 1 ? '' : 's'} on this floor
              </span>
            )}
            <span data-testid="generated-programme" className="truncate">
              {programmeText ? `Programme: ${programmeText}` : 'Programme: no rooms on this floor'}
            </span>
          </div>
          <p className="text-[10px] leading-snug text-[var(--text-3)] truncate" title={generatedProfile.intent}>
            {generatedProfile.intent}
          </p>
        </div>
      )}

      {/* 3. Storey Switcher Tabs (Rendered when multi-floor) */}
      {renderFloorSwitcher(false)}

      {/* 3. Toolbar row below header */}
      <div className="flex items-center justify-between gap-1 sm:gap-2 px-2 sm:px-3.5 py-1.5 sm:py-2 border-b border-[var(--hairline)] bg-[var(--fill)]/30 flex-nowrap overflow-x-auto scrollbar-none">
        <div className="flex items-center gap-1 sm:gap-2 shrink-0">
          {/* Mode Selector: CAD vs Paper */}
          <div className="flex items-center bg-[var(--fill)] rounded-[10px] p-[2px] sm:p-[3px] shadow-[inset_0_1px_2px_rgba(0,0,0,0.06)]">
            <button
              type="button"
              onClick={() => setMode('cad')}
              className={`h-6 px-1.5 sm:px-2.5 rounded-[8px] text-[10px] sm:text-[11px] font-semibold flex items-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50 ${mode === 'cad'
                  ? 'bg-[var(--segmented-active-bg)] text-[var(--segmented-active-label)] bw-segmented-active-shadow'
                  : 'text-[var(--text-2)] hover:text-[var(--text-1)]'
                }`}
            >
              CAD
            </button>
            <button
              type="button"
              onClick={() => setMode('paper')}
              className={`h-6 px-1.5 sm:px-2.5 rounded-[8px] text-[10px] sm:text-[11px] font-semibold flex items-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50 ${mode === 'paper'
                  ? 'bg-[var(--segmented-active-bg)] text-[var(--segmented-active-label)] bw-segmented-active-shadow'
                  : 'text-[var(--text-2)] hover:text-[var(--text-1)]'
                }`}
            >
              Paper
            </button>
          </div>

          {/* Ghost Core Overlay Toggle (Multi-floor upper storeys) */}
          {isMultiStorey && multiStorey!.floors.length > 1 && (
            <button
              type="button"
              data-testid="ghost-overlay-toggle"
              aria-pressed={showGhostOverlay}
              onClick={() => setShowGhostOverlay((v) => !v)}
              disabled={activeFloorIndex === 0}
              title={
                activeFloorIndex === 0
                  ? 'Ground Floor is the primary Anchor Core (Ghost overlay appears on upper floors)'
                  : showGhostOverlay
                    ? 'Hide F0 Core Ghost Overlay'
                    : 'Show F0 Core Ghost Overlay (Verifying vertical stacking alignment)'
              }
              className={`h-6 sm:h-7 px-1.5 sm:px-2.5 rounded-[9px] text-[10px] sm:text-[11px] font-semibold flex items-center gap-1 sm:gap-1.5 transition-colors duration-150 ease-out cursor-pointer select-none active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50 disabled:active:scale-100 ${activeFloorIndex === 0
                  ? 'opacity-50 cursor-not-allowed bg-[var(--fill)] text-[var(--text-3)]'
                  : showGhostOverlay
                    ? 'bg-amber-500/15 text-[var(--semantic-amber-ink)] border border-amber-500/30 shadow-[inset_0_0_0_1px_rgba(245,158,11,0.12),0_1px_3px_rgba(245,158,11,0.15)]'
                    : 'bg-[var(--fill)] text-[var(--text-2)] hover:text-[var(--text-1)] hover:bg-[var(--fill-hover)]'
                }`}
            >
              <Icon
                name="layers"
                size={12}
                className={showGhostOverlay && safeFloorIndex > 0 ? 'text-[var(--semantic-amber-ink)]' : ''}
              />
              <span className="hidden sm:inline">{safeFloorIndex === 0 ? 'F0 Anchor' : showGhostOverlay ? 'Ghost Core: ON' : 'Ghost Core: OFF'}</span>
              <span className="inline sm:hidden">{safeFloorIndex === 0 ? 'Anchor' : showGhostOverlay ? 'Ghost: ON' : 'Ghost: OFF'}</span>
            </button>
          )}
        </div>

        {/* Zoom Controls & Expand Action (segmented cluster) */}
        <div className="flex items-center gap-1 sm:gap-2 shrink-0">
          <div className="flex items-center gap-0.5 bg-[var(--fill)] rounded-[10px] p-[2px] sm:p-[3px] shadow-[inset_0_1px_2px_rgba(0,0,0,0.06)]">
            <button
              type="button"
              onClick={handleZoomOut}
              disabled={zoom <= 1.0}
              title="Zoom Out"
              aria-label="Zoom Out"
              className="bw-touch-target w-6 h-6 sm:w-7 sm:h-7 rounded-[5px] sm:rounded-[6px] hover:bg-[var(--fill-hover)] disabled:opacity-40 disabled:hover:bg-transparent text-[var(--text-1)] flex items-center justify-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.92] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50"
            >
              <Icon name="minus" size={13} />
            </button>
            <span
              data-testid="blueprint-zoom-value"
              className="font-mono text-[10px] sm:text-[12px] text-[var(--text-2)] tabular-nums min-w-[28px] sm:min-w-[38px] text-center font-semibold select-none"
            >
              {Math.round(zoom * 100)}%
            </span>
            <button
              type="button"
              onClick={handleZoomIn}
              disabled={zoom >= 2.5}
              title="Zoom In"
              aria-label="Zoom In"
              className="bw-touch-target w-6 h-6 sm:w-7 sm:h-7 rounded-[5px] sm:rounded-[6px] hover:bg-[var(--fill-hover)] disabled:opacity-40 disabled:hover:bg-transparent text-[var(--text-1)] flex items-center justify-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.92] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50"
            >
              <Icon name="plus" size={13} />
            </button>
            <button
              type="button"
              onClick={handleReset}
              title="Reset to Full Sheet"
              aria-label="Reset view to full sheet"
              className="bw-touch-target w-6 h-6 sm:w-7 sm:h-7 rounded-[5px] sm:rounded-[6px] hover:bg-[var(--fill-hover)] text-[var(--text-1)] flex items-center justify-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.92] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50"
            >
              <Icon name="refresh" size={13} />
            </button>
          </div>

          {/* Quick-Download PDF Dossier Button */}
          <button
            type="button"
            id="blueprint-export-dossier-btn"
            onClick={handleExportPdf}
            disabled={isExportingPdf || isStale}
            title={
              isStale
                ? 'Parameters changed — regenerate blueprint before exporting.'
                : 'Export Multi-Page Architectural PDF Dossier (Cover Sheet 10.0 + Floor Sheets 10.1-10.N)'
            }
            aria-label="Export Dossier (PDF)"
            className={`h-6 sm:h-7 px-1.5 sm:px-2.5 rounded-[9px] text-[10px] sm:text-[11px] font-semibold flex items-center gap-1 sm:gap-1.5 transition-colors duration-150 ease-out select-none ${isStale
                ? 'opacity-40 cursor-not-allowed bg-[var(--fill)] text-[var(--text-3)] border border-[var(--hairline)]'
                : 'bg-red-500/10 hover:bg-red-500/20 active:bg-red-500/25 text-red-800 dark:text-red-200 border border-red-500/25 shadow-[inset_0_1px_0_rgba(255,255,255,0.15),0_1px_2px_rgba(220,38,38,0.12)] cursor-pointer active:scale-[0.97] disabled:opacity-50 disabled:cursor-not-allowed disabled:active:scale-100'
              }`}
          >
            {isExportingPdf ? (
              <>
                <Icon name="loader" size={12} className="animate-spin text-red-500" />
                <span className="whitespace-nowrap hidden sm:inline">Exporting...</span>
                <span className="whitespace-nowrap inline sm:hidden">...</span>
              </>
            ) : (
              <>
                <Icon name="file-text" size={12} />
                <span className="whitespace-nowrap hidden sm:inline">Export Dossier (PDF)</span>
                <span className="whitespace-nowrap inline sm:hidden">PDF</span>
              </>
            )}
          </button>

          <button
            type="button"
            data-testid="blueprint-expand"
            onClick={() => setIsModalOpen(true)}
            title="Open Fullscreen Blueprint Modal"
            aria-label="Open Fullscreen Blueprint"
            className="bw-touch-target w-6 h-6 sm:w-8 sm:h-8 rounded-[9px] bg-[var(--accent-tint)] text-[var(--accent-ink)] hover:brightness-105 active:scale-[0.92] flex items-center justify-center transition-colors duration-150 ease-out cursor-pointer shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50"
          >
            <Icon name="maximize" size={13} />
          </button>
        </div>
      </div>

      {/* 3b. Framing modes: the same sheet, three crops. No re-inject, no reveal. */}
      <div className="flex items-center justify-between gap-2 px-2.5 sm:px-3.5 py-1.5 border-b border-[var(--hairline)] bg-[var(--fill)]/20">
        {renderViewModeSwitcher(false)}
        <span
          data-testid="blueprint-view-mode-status"
          aria-live="polite"
          title={viewModeHint}
          className="hidden sm:inline text-[10px] text-[var(--text-3)] truncate text-right select-none"
        >
          {viewModeHint}
        </span>
      </div>

      {/* Active Validation Highlight Indicator */}
      {validationHighlight && (
        <div
          data-testid="blueprint-validation-highlight-bar"
          className="flex items-center justify-between gap-2 px-2.5 sm:px-3.5 py-1.5 border-b border-[var(--accent)]/25 bg-[var(--accent-tint)] text-[11px] text-[var(--accent-ink)]"
        >
          <div className="flex items-center gap-1.5 min-w-0">
            <Icon name="crosshair" size={12} className="shrink-0" />
            <span className="font-mono font-semibold shrink-0">{validationHighlight.ruleId}</span>
            <span className="truncate text-[var(--text-1)]">{validationHighlight.title}</span>
          </div>
          {onClearValidationHighlight && (
            <button
              type="button"
              onClick={onClearValidationHighlight}
              aria-label="Clear validation highlight"
              className="px-1.5 py-0.5 rounded-[5px] hover:bg-[var(--fill)] text-[10px] font-semibold text-[var(--accent-ink)] inline-flex items-center gap-1 shrink-0 cursor-pointer"
            >
              <Icon name="x" size={11} />
              <span>Clear</span>
            </button>
          )}
        </div>
      )}

      {/* 4. Canvas Preview */}
      <div
        className="relative w-full min-h-[320px] h-[360px] sm:h-[400px] lg:h-[440px] overflow-hidden select-none cursor-pointer group"
        style={{ backgroundColor: 'var(--blueprint-bg)' }}
        onClick={() => {
          // The whole canvas opens the modal — but a drag that ended here is a
          // pan gesture, not a click (mouse and touch alike).
          if (dragMovedRef.current || cardGestures.movedRef.current) return;
          setIsModalOpen(true);
        }}
        title="Click to open full-size blueprint modal"
      >
        {/* Subtle grid pattern */}
        <svg
          className="absolute inset-0 w-full h-full pointer-events-none opacity-20"
          xmlns="http://www.w3.org/2000/svg"
        >
          <defs>
            <pattern id="viewer-ambient-grid" width="40" height="40" patternUnits="userSpaceOnUse">
              <path d="M 40 0 L 0 0 0 40" fill="none" stroke="currentColor" strokeWidth="0.5" />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill="url(#viewer-ambient-grid)" className="text-[var(--hairline)]" />
        </svg>

        {/* Pan & Zoom Transform Wrapper (mouse + touch: the sheet is a
            fixed-fidelity artifact — gestures move the viewport over it) */}
        <div
          ref={cardCanvasRef}
          role="region"
          data-testid="blueprint-viewport"
          aria-label="Blueprint viewport. Plus and minus zoom, 0 fits the sheet, arrow keys pan."
          tabIndex={0}
          onKeyDown={(e) => handleSheetKeyDown(e, false)}
          className="w-full h-full flex items-center justify-center p-3 transition-transform will-change-transform focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--accent)]/55"
          style={{
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            transformOrigin: 'center center',
            transition: isPanning ? 'none' : 'transform 0.15s ease-out',
            touchAction: 'none',
          }}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onTouchStart={cardGestures.onTouchStart}
          onTouchMove={cardGestures.onTouchMove}
          onTouchEnd={cardGestures.onTouchEnd}
        >
          {injectReady ? (
            <div
              ref={cardSheetRef}
              data-testid="blueprint-sheet-card"
              className="relative flex items-center justify-center w-full h-full drop-shadow-md"
              dangerouslySetInnerHTML={{ __html: renderSvg }}
            />
          ) : (
            /* Same box, same footprint: the sheet swaps in without moving it. */
            <div
              className="relative flex items-center justify-center w-full h-full"
              aria-busy="true"
              aria-label="Loading floor sheet"
            >
              <div className="report-skeleton w-[240px] h-[300px] rounded-[10px]" />
            </div>
          )}
        </div>

        {/* Expand Sheet cue: always visible — a hover-only affordance would
            never be discovered on touch, and a persistent cue helps everywhere. */}
        <div className="absolute bottom-2.5 right-2.5 px-2.5 py-1 rounded-full vibrancy-pill text-[11px] font-medium text-[var(--text-1)] border border-[var(--panel-border-color)] flex items-center gap-1 shadow-sm pointer-events-none">
          <Icon name="maximize" size={12} className="text-[var(--accent-ink)]" />
          <span>Expand Sheet</span>
        </div>
      </div>

      {/* 5. Per-Floor Room Legend & Site Policy / Wedge Legend */}
      {viewTab === 'site' && effectiveSitePlan ? (
        <div className="flex flex-col gap-2.5 p-3 border-t border-[var(--hairline)] bg-[var(--card-bg-subtle)]/30">
          {/* Drawing Status Stamp */}
          {effectiveSitePlan.drawing_status_stamp && (
            <div className="p-2.5 rounded-[8px] bg-red-500/10 border border-red-500/30 text-red-600 dark:text-red-400 font-mono text-[11px] font-semibold tracking-wide flex items-center gap-2">
              <span className="px-1.5 py-0.5 rounded bg-red-600 text-white text-[9px] font-bold tracking-wider uppercase shrink-0">
                STATUS STAMP
              </span>
              <span className="truncate">{effectiveSitePlan.drawing_status_stamp}</span>
            </div>
          )}

          {/* Derivation Chain Banner */}
          {effectiveSitePlan.derivation_text && (
            <div className="p-2.5 rounded-[8px] bg-[var(--card-bg)] border border-[var(--hairline)] flex flex-col gap-1 text-[11px]">
              <div className="flex items-center gap-2">
                <span className="text-[9px] px-1.5 py-0.5 rounded font-bold uppercase tracking-wider bg-sky-500/20 text-sky-700 dark:text-sky-300">
                  Derivation Chain
                </span>
                <span className="font-mono text-[11px] text-[var(--text-1)] font-medium">
                  {effectiveSitePlan.derivation_text}
                </span>
              </div>
              {effectiveSitePlan.derivation_chain && effectiveSitePlan.derivation_chain.length > 0 && (
                <div className="flex items-center gap-1.5 text-[10px] font-mono text-[var(--text-3)] overflow-x-auto py-0.5">
                  {effectiveSitePlan.derivation_chain.map((step, idx) => (
                    <React.Fragment key={idx}>
                      <span className="px-1.5 py-0.5 rounded bg-[var(--fill)] border border-[var(--hairline)] text-[var(--text-2)] whitespace-nowrap">
                        {step}
                      </span>
                      {idx < (effectiveSitePlan.derivation_chain?.length ?? 0) - 1 && (
                        <Icon name="chevron-right" size={10} className="text-[var(--text-3)] inline-block align-middle" />
                      )}
                    </React.Fragment>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Parking Envelope & ECS Coexistence */}
          {effectiveSitePlan.parking && (
            <div className={`p-2.5 rounded-[6px] border text-[11px] flex flex-col gap-1.5 ${effectiveSitePlan.parking.coexistence_status === 'COEXISTENT'
                ? 'bg-[var(--semantic-green)]/10 border-[var(--semantic-green)]/25 text-[var(--semantic-green-ink)]'
                : 'bg-[var(--semantic-amber)]/10 border-[var(--semantic-amber)]/30 text-[var(--semantic-amber-ink)]'
              }`}>
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="flex items-center gap-2">
                  <span className={`inline-flex items-center gap-1 text-[9px] px-1.5 py-0.5 rounded-[4px] font-bold uppercase tracking-wider ${effectiveSitePlan.parking.coexistence_status === 'COEXISTENT'
                      ? 'bg-[var(--semantic-green)]/20 text-[var(--semantic-green-ink)]'
                      : 'bg-[var(--semantic-amber)]/20 text-[var(--semantic-amber-ink)]'
                    }`}>
                    Parking ({effectiveSitePlan.parking.provided_ecs}/{effectiveSitePlan.parking.required_ecs} ECS)
                    {ECS_DISCLOSURE}
                  </span>
                  <span className="font-medium text-[var(--text-1)]">
                    {effectiveSitePlan.parking.bays.length} Bays (2.5m x 5.0m) + Drive Aisle ({effectiveSitePlan.parking.drive_aisle_width_m}m)
                  </span>
                </div>
                <span className="text-[10px] font-mono font-medium">
                  {effectiveSitePlan.parking.total_parking_area_sqm.toFixed(1)} m²
                </span>
              </div>
              {effectiveSitePlan.parking.deficit_warning && (
                <div className="text-[11px] font-medium text-[var(--semantic-amber-ink)] flex items-start gap-1.5 bg-amber-500/10 p-2 rounded border border-amber-500/20">
                  <Icon name="alert-triangle" size={13} className="shrink-0 text-[var(--semantic-amber-ink)] mt-0.5" />
                  <div>
                    <p className="font-semibold">{effectiveSitePlan.parking.deficit_warning}</p>
                    {effectiveSitePlan.parking.coexistence_options && effectiveSitePlan.parking.coexistence_options.length > 0 && (
                      <ul className="list-disc list-inside mt-1 space-y-0.5 text-[10px]">
                        {effectiveSitePlan.parking.coexistence_options.map((opt, oIdx) => (
                          <li key={oIdx}>{opt}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Declared Policy */}
          {effectiveSitePlan.design_policy && (
            <div className="flex flex-col gap-1 p-2.5 rounded-[10px] bg-amber-500/10 border border-amber-500/20 text-[12px]">
              <div className="flex items-center gap-2">
                <span className="text-[10px] px-1.5 py-0.5 rounded font-bold uppercase tracking-wider bg-amber-500/25 text-amber-800 dark:text-amber-200">
                  Declared Policy
                </span>
                <span className="font-semibold text-[var(--text-1)]">
                  {effectiveSitePlan.design_policy}
                </span>
              </div>
              {effectiveSitePlan.design_policy_rationale && (
                <span className="text-[11px] text-[var(--text-2)] pl-1">
                  Rationale: {effectiveSitePlan.design_policy_rationale}
                </span>
              )}
              {effectiveSitePlan.waste_warning_triggered && (
                <span className="text-[11px] font-medium text-[var(--semantic-amber-ink)] pl-1 flex items-center gap-1 mt-0.5">
                  <Icon name="alert-triangle" size={12} className="shrink-0 text-[var(--semantic-amber-ink)]" />
                  Best orthogonal footprint wastes {effectiveSitePlan.waste_pct?.toFixed(1)}% of buildable area (&gt;25%). Plot rotation alternatives evaluated; functional wedge absorption active.
                </span>
              )}
            </div>
          )}

          {/* Functional Wedges */}
          {effectiveSitePlan.wedge_zones && effectiveSitePlan.wedge_zones.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] font-semibold text-[var(--text-3)] uppercase tracking-wider">
                Functional Wedges ({effectiveSitePlan.wedge_zones.length}):
              </span>
              {effectiveSitePlan.wedge_zones.map((wz) => (
                <div
                  key={wz.wedge_id}
                  className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[12px] font-medium whitespace-nowrap select-none border border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-200"
                >
                  <span className="w-2.5 h-2.5 rounded-full shrink-0 bg-amber-500" />
                  <span className="text-[11px] font-mono font-semibold opacity-75">{wz.wedge_id}</span>
                  <span className="text-[12px] font-medium">{wz.name}</span>
                  <span className="text-[11px] font-mono opacity-80">{wz.area_sqm.toFixed(1)}m²</span>
                  <span className="text-[9px] px-1 py-0.2 rounded font-bold uppercase tracking-wider bg-amber-500/20 text-[var(--semantic-amber-ink)]">
                    {wz.is_enclosed_storage ? 'Enclosed Storage' : 'Non-Carpet'}
                  </span>
                </div>
              ))}
            </div>
          )}

          {/* 8-Point Site Sheet Completeness Checklist */}
          {effectiveSitePlan.checklist && (
            <div className="flex items-center gap-2 overflow-x-auto py-1 text-[10px] font-mono border-t border-[var(--hairline)]/40 pt-2">
              <span className="font-semibold text-[var(--text-3)] uppercase tracking-wider shrink-0">8-Pt Checklist:</span>
              {Object.entries(effectiveSitePlan.checklist).map(([key, val]) => (
                <span
                  key={key}
                  className={`px-1.5 py-0.5 rounded whitespace-nowrap border ${val
                      ? 'bg-emerald-500/10 text-[var(--semantic-green-ink)] border-emerald-500/30'
                      : 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/30'
                    }`}
                >
                  {val ? (
                    <Icon name="check" size={11} className="inline-block align-[-2px] text-[var(--semantic-green-ink)]" />
                  ) : (
                    <Icon name="x" size={11} className="inline-block align-[-2px] text-[var(--semantic-red-ink)]" />
                  )}{' '}
                  {key.replace(UNDERSCORE_RE, ' ')}
                </span>
              ))}
            </div>
          )}

          {/* Annotation Status Taxonomy Legend */}
          <div className="flex flex-wrap items-center gap-2 pt-1.5 border-t border-[var(--hairline)]/50 text-[10px]">
            <span className="font-semibold text-[var(--text-3)] uppercase tracking-wider">Status Taxonomy:</span>
            <span className="px-1.5 py-0.5 rounded-[4px] bg-[var(--semantic-green)]/12 text-[var(--semantic-green-ink)] font-mono font-semibold border border-[var(--semantic-green)]/30">
              VERIFIED: Closed Polygon
            </span>
            <span className="px-1.5 py-0.5 rounded-[4px] bg-[var(--accent-tint)] text-[var(--accent-ink)] font-mono font-semibold border border-[var(--accent)]/30">
              CALCULATED: Formula / Setback
            </span>
            <span className="px-1.5 py-0.5 rounded-[4px] bg-[var(--semantic-amber)]/12 text-[var(--semantic-amber-ink)] font-mono font-semibold border border-[var(--semantic-amber)]/30">
              ASSUMED: Inferred Boundary
            </span>
            <span className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-secondary)] text-[var(--text-2)] font-mono font-semibold border border-[var(--hairline)]">
              RECOMMENDED: Best-Practice Access
            </span>
          </div>
        </div>
      ) : currentPlacements.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 p-3 border-t border-[var(--hairline)] bg-[var(--card-bg-subtle)]/30">
          <div className="flex items-center gap-1.5 mr-1 shrink-0">
            <span className="text-[11px] font-semibold text-[var(--text-3)] uppercase tracking-wider">
              {currentFloor ? `${currentFloor.floor_name}:` : 'Legend:'}
            </span>
            {currentFloor && (
              <span className="text-[10px] text-[var(--text-3)] font-mono">
                ({currentFloor.rooms.length} zones)
              </span>
            )}
          </div>
          {roomChips.map((chip, pIdx) => (
            <button
              type="button"
              key={`${chip.roomId}-${pIdx}`}
              data-testid={`room-chip-${chip.roomId}`}
              aria-pressed={activeRoomId === chip.roomId}
              onClick={() => {
                onClearValidationHighlight?.();
                setSelectedRoomId((current) => (current === chip.roomId ? null : chip.roomId));
              }}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-[5px] text-[12px] font-medium whitespace-nowrap select-none border transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50 ${activeRoomId === chip.roomId
                  ? 'ring-2 ring-[var(--accent)]/60 border-[var(--accent)]/60'
                  : ''
                } ${chip.isCore
                  ? 'bg-[var(--accent-tint)] border-[var(--accent)]/30 text-[var(--accent-ink)]'
                  : chip.isTerraceBand
                    ? 'bg-[var(--surface-secondary)] border-[var(--hairline)] text-[var(--text-1)]'
                    : 'bg-[var(--fill)] border-[var(--hairline)] text-[var(--text-1)]'
                }`}
            >
              <span
                className="w-2 h-2 rounded-full shrink-0"
                style={{ backgroundColor: chip.chipDotColor }}
              />
              <span className="text-[11px] font-mono font-semibold">[{pIdx + 1}]</span>
              <span className="text-[12px] font-medium">{chip.chipLabel}</span>
              {chip.areaSqm !== undefined && (
                <span className="text-[11px] font-mono">{chip.areaSqm.toFixed(2)}m²</span>
              )}
              <span className="text-[10px] text-[var(--text-3)] font-normal">({chip.chipZone})</span>
              {chip.isCore && (
                <span className="text-[9px] px-1 py-0.2 rounded-[3px] font-bold uppercase bg-[var(--accent)]/15 text-[var(--accent-ink)] tracking-wider">
                  Core
                </span>
              )}
              {chip.isTerraceBand && (
                <span className="text-[9px] px-1.5 py-0.2 rounded-[3px] font-bold uppercase bg-[var(--fill)] text-[var(--text-2)] tracking-wider">
                  TERRACE / Non-Carpet
                </span>
              )}
            </button>
          ))}
          {selectedRoom && (
            <div
              data-testid="room-inspector"
              className="w-full mt-1 rounded-[6px] border border-[var(--hairline)] bg-[var(--card-bg)] p-2.5 space-y-2"
            >
              <div className="flex items-start justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-1.5 flex-wrap min-w-0">
                  <span className="w-2 h-2 rounded-full shrink-0 bg-[var(--accent)]" />
                  <span className="text-[12px] font-semibold text-[var(--text-1)]">
                    {selectedRoom.identity?.name || selectedRoom.room_name}
                  </span>
                  <span className="text-[10px] font-mono text-[var(--text-3)]">
                    {selectedRoom.space_type_id || selectedRoom.identity?.space_type_id || selectedRoom.room_id}
                  </span>
                  {selectedRoom.unit_id && (
                    <span className="text-[9px] px-1 py-0.2 rounded bg-sky-500/15 text-sky-700 dark:text-sky-300 font-semibold uppercase tracking-wider">
                      {selectedRoom.unit_id}
                    </span>
                  )}
                  {selectedRoom.identity?.is_wet && (
                    <span className="text-[9px] px-1 py-0.2 rounded bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 font-semibold uppercase tracking-wider">
                      Wet room
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  data-testid="room-inspector-close"
                  onClick={() => setSelectedRoomId(null)}
                  className="w-5 h-5 rounded-[5px] hover:bg-[var(--fill-hover)] text-[var(--text-2)] flex items-center justify-center cursor-pointer shrink-0"
                  aria-label="Close room inspector"
                >
                  <Icon name="x" size={11} />
                </button>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5 text-[10px]">
                <div className="rounded-[6px] bg-[var(--fill)]/70 px-2 py-1.5">
                  <div className="text-[9px] uppercase tracking-wider text-[var(--text-3)]">Clear area</div>
                  <div className="font-mono font-semibold text-[var(--text-1)]">
                    {(selectedRoomClearArea ?? selectedRoom.area_sqm).toFixed(2)} m²
                  </div>
                </div>
                <div className="rounded-[6px] bg-[var(--fill)]/70 px-2 py-1.5">
                  <div className="text-[9px] uppercase tracking-wider text-[var(--text-3)]">Gross allocation</div>
                  <div className="font-mono font-semibold text-[var(--text-1)]">{selectedRoom.area_sqm.toFixed(2)} m²</div>
                </div>
                <div className="rounded-[6px] bg-[var(--fill)]/70 px-2 py-1.5">
                  <div className="text-[9px] uppercase tracking-wider text-[var(--text-3)]">Code minimum</div>
                  <div className="font-mono font-semibold text-[var(--text-1)]">
                    {selectedRoom.identity ? `${selectedRoom.identity.min_area_sqm.toFixed(1)} m² / ${selectedRoom.identity.min_width_m.toFixed(1)} m` : 'Not resolved'}
                  </div>
                </div>
                <div className="rounded-[6px] bg-[var(--fill)]/70 px-2 py-1.5">
                  <div className="text-[9px] uppercase tracking-wider text-[var(--text-3)]">Envelope</div>
                  <div className="font-mono font-semibold text-[var(--text-1)]">
                    {selectedRoom.width_m.toFixed(2)} × {selectedRoom.depth_m.toFixed(2)} m
                  </div>
                </div>
                <div className="rounded-[6px] bg-[var(--fill)]/70 px-2 py-1.5">
                  <div className="text-[9px] uppercase tracking-wider text-[var(--text-3)]">Hygiene</div>
                  <div className="font-semibold text-[var(--text-1)] capitalize">
                    {selectedRoom.identity?.hygiene_class || 'unclassified'}
                  </div>
                </div>
                <div className="rounded-[6px] bg-[var(--fill)]/70 px-2 py-1.5">
                  <div className="text-[9px] uppercase tracking-wider text-[var(--text-3)]">Ventilation</div>
                  <div className="font-semibold text-[var(--text-1)]">{selectedRoomVentilation}</div>
                </div>
                <div className="rounded-[6px] bg-[var(--fill)]/70 px-2 py-1.5">
                  <div className="text-[9px] uppercase tracking-wider text-[var(--text-3)]">Furniture</div>
                  <div className={`font-semibold ${selectedRoomFurniture.length === 0 ? 'text-[var(--text-3)]' : selectedRoomFurnitureOk ? 'text-[var(--semantic-green-ink)]' : 'text-[var(--semantic-amber-ink)]'}`}>
                    {selectedRoomFurniture.length === 0 ? 'None required' : `${selectedRoomFurniture.length} placed${selectedRoomFurnitureOk ? '' : ' · short'}`}
                  </div>
                </div>
                <div className="rounded-[6px] bg-[var(--fill)]/70 px-2 py-1.5">
                  <div className="text-[9px] uppercase tracking-wider text-[var(--text-3)]">Openings / shafts</div>
                  <div className="font-semibold text-[var(--text-1)]">
                    {selectedRoomWindows.length} win · {selectedRoomDoors.length} door · {selectedRoomShafts.length} shaft
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-2 flex-wrap text-[10px] text-[var(--text-2)]">
                <span className="font-mono">{selectedRoom.fixtures?.length || 0} fixtures</span>
                <span className="text-[var(--text-3)]">•</span>
                <span>{selectedRoom.identity?.daylight_req ? 'Daylight required' : 'Daylight not required'}</span>
                <span className="text-[var(--text-3)]">•</span>
                <span>{selectedRoom.identity?.clear_area_basis ? `${selectedRoom.identity.clear_area_basis} basis` : 'area basis unresolved'}</span>
                {selectedRoom.orientation_rationale && (
                  <>
                    <span className="text-[var(--text-3)]">•</span>
                    <span className="truncate" title={selectedRoom.orientation_rationale}>{selectedRoom.orientation_rationale}</span>
                  </>
                )}
              </div>
            </div>
          )}
          {safeFloorIndex === 0 && interiorWedgeZones.map((wz) => (
            <div
              key={`interior-wedge-${wz.wedge_id}`}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[12px] font-medium whitespace-nowrap select-none border border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-200"
            >
              <span className="w-2.5 h-2.5 rounded-full shrink-0 bg-amber-500" />
              <span className="text-[11px] font-mono font-semibold opacity-75">[{wz.wedge_id}]</span>
              <span className="text-[12px] font-medium">{wz.name}</span>
              <span className="text-[11px] font-mono opacity-80">{wz.area_sqm.toFixed(1)}m²</span>
              <span className="text-[9px] px-1 py-0.2 rounded font-bold uppercase tracking-wider bg-amber-500/20 text-[var(--semantic-amber-ink)]">
                {wz.is_enclosed_storage ? 'Enclosed BUA' : 'Non-Carpet Wedge'}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* 6. macOS-Style Fullscreen Sheet Modal */}
      {isModalOpen &&
        ReactDOM.createPortal(
          <div
            className="fixed inset-0 z-[2000] bg-black/50 backdrop-blur-[20px] flex items-center justify-center p-3 sm:p-6 animate-fade-in"
            onClick={() => setIsModalOpen(false)}
          >
            <div
              ref={modalPanelRef}
              role="dialog"
              aria-modal="true"
              aria-label={`${isMultiStorey && currentFloor ? currentFloor.floor_name : 'Architectural floor plan'} — fullscreen blueprint`}
              tabIndex={-1}
              className="vibrancy-panel rounded-[18px] max-w-[92vw] max-h-[88vh] w-full h-full flex flex-col shadow-2xl border border-[var(--panel-border-color)] overflow-hidden outline-none"
              onClick={(e) => e.stopPropagation()}
            >
              {/* Modal Header */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 px-3 sm:px-5 py-2.5 sm:py-3 border-b border-[var(--hairline)]">
                <div className="flex items-center justify-between sm:justify-start gap-3 min-w-0 w-full sm:w-auto">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <div className="w-8 h-8 rounded-[10px] bg-[var(--accent-tint)] text-[var(--accent-ink)] flex items-center justify-center shrink-0">
                      <Icon name="blueprint" size={16} />
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <h3 className="text-[14px] sm:text-[16px] font-semibold text-[var(--text-1)] tracking-tight whitespace-nowrap">
                          {isMultiStorey && currentFloor ? `${currentFloor.floor_name}` : 'Architectural Floor Plan'}
                        </h3>
                        {isStale && (
                          <span
                            data-testid="modal-stale-plan-chip"
                            title="Parameters changed — regenerate blueprint before exporting."
                            className="font-mono text-[10px] sm:text-[11px] font-semibold text-amber-800 dark:text-amber-200 bg-amber-500/20 border border-amber-500/40 px-1.5 py-0.5 rounded-[6px] whitespace-nowrap flex items-center gap-1 select-none"
                          >
                            <Icon name="alert-triangle" size={11} className="text-[var(--semantic-amber-ink)] shrink-0" />
                            <span>Parameters changed</span>
                          </span>
                        )}
                        <span
                          data-testid="modal-blueprint-freshness-token"
                          className="font-mono text-[10px] sm:text-[11px] font-semibold text-[var(--text-1)] bg-[var(--accent-tint)] px-1.5 py-0.5 rounded-[6px] whitespace-nowrap border border-[var(--accent)]/20 max-w-[180px] sm:max-w-xs truncate"
                        >
                          {freshnessToken}
                        </span>
                        {multiStorey && (
                          <span
                            data-testid="modal-generated-typology-chip"
                            title={generatedProfile.intent}
                            className="font-mono text-[10px] font-semibold text-[var(--accent-ink)] bg-[var(--accent-tint)] border border-[var(--accent)]/25 px-1.5 py-0.5 rounded-[4px] whitespace-nowrap"
                          >
                            {generatedProfile.shortCode}
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] sm:text-[12px] text-[var(--text-2)] truncate">
                        {isMultiStorey ? `Multi-Storey CAD Drafting (${multiStorey?.total_storeys} Levels)` : 'CAD 2D Drafting (Single Level Ground)'} &bull; {(plotWidthM || 10).toFixed(1)}m x {(plotDepthM || 12).toFixed(1)}m Grid
                        {isMultiStorey && currentFloor && ` • Elevation +${(currentFloor.floor_index * 3.0).toFixed(1)}m`}
                      </p>
                    </div>
                  </div>
                  {/* Mobile-only close button */}
                  <button
                    type="button"
                    onClick={() => setIsModalOpen(false)}
                    data-blueprint-modal-close
                    className="sm:hidden w-8 h-8 rounded-[9px] bg-[var(--fill)] hover:bg-[var(--fill-hover)] text-[var(--text-2)] hover:text-[var(--text-1)] flex items-center justify-center transition-colors duration-150 cursor-pointer active:scale-[0.92] shrink-0"
                    aria-label="Close modal"
                  >
                    <Icon name="x" size={16} />
                  </button>
                </div>

                <div className="flex items-center gap-1.5 sm:gap-2 flex-wrap sm:flex-nowrap justify-between sm:justify-end w-full sm:w-auto">
                  {/* Mode switcher in modal */}
                  <div className="flex items-center bg-[var(--fill)] rounded-[10px] p-[2px] sm:p-[3px] mr-1 shadow-[inset_0_1px_2px_rgba(0,0,0,0.06)]">
                    <button
                      type="button"
                      onClick={() => setMode('cad')}
                      className={`h-6 px-2.5 sm:px-3 rounded-[6px] sm:rounded-[7px] text-[11px] sm:text-[12px] font-semibold flex items-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50 ${mode === 'cad'
                          ? 'bg-[var(--segmented-active-bg)] text-[var(--segmented-active-label)] bw-segmented-active-shadow'
                          : 'text-[var(--text-2)] hover:text-[var(--text-1)]'
                        }`}
                    >
                      CAD
                    </button>
                    <button
                      type="button"
                      onClick={() => setMode('paper')}
                      className={`h-6 px-2.5 sm:px-3 rounded-[6px] sm:rounded-[7px] text-[11px] sm:text-[12px] font-semibold flex items-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50 ${mode === 'paper'
                          ? 'bg-[var(--segmented-active-bg)] text-[var(--segmented-active-label)] bw-segmented-active-shadow'
                          : 'text-[var(--text-2)] hover:text-[var(--text-1)]'
                        }`}
                    >
                      Paper
                    </button>
                  </div>

                  {/* Ghost Core Toggle in Modal */}
                  {isMultiStorey && multiStorey!.floors.length > 1 && (
                    <button
                      type="button"
                      onClick={() => setShowGhostOverlay((v) => !v)}
                      disabled={safeFloorIndex === 0}
                      title={
                        safeFloorIndex === 0
                          ? 'Ground Floor is the primary Anchor Core'
                          : showGhostOverlay
                            ? 'Hide F0 Core Ghost Overlay'
                            : 'Show F0 Core Ghost Overlay'
                      }
                      className={`h-7 sm:h-8 px-2 sm:px-2.5 rounded-[8px] sm:rounded-[9px] text-[10px] sm:text-[11px] font-semibold flex items-center gap-1 sm:gap-1.5 transition-colors duration-150 ease-out cursor-pointer mr-1 select-none active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50 disabled:active:scale-100 ${safeFloorIndex === 0
                          ? 'opacity-50 cursor-not-allowed bg-[var(--fill)] text-[var(--text-3)]'
                          : showGhostOverlay
                            ? 'bg-amber-500/15 text-[var(--semantic-amber-ink)] border border-amber-500/30 shadow-[inset_0_0_0_1px_rgba(245,158,11,0.12),0_1px_3px_rgba(245,158,11,0.15)]'
                            : 'bg-[var(--fill)] text-[var(--text-2)] hover:text-[var(--text-1)] hover:bg-[var(--fill-hover)]'
                        }`}
                    >
                      <Icon
                        name="layers"
                        size={12}
                        className={showGhostOverlay && safeFloorIndex > 0 ? 'text-[var(--semantic-amber-ink)]' : ''}
                      />
                      <span className="hidden sm:inline">{safeFloorIndex === 0 ? 'F0 Anchor' : showGhostOverlay ? 'Ghost: ON' : 'Ghost: OFF'}</span>
                      <span className="inline sm:hidden">{safeFloorIndex === 0 ? 'Anchor' : showGhostOverlay ? 'Ghost: ON' : 'Ghost: OFF'}</span>
                    </button>
                  )}

                  {/* Modal Zoom Controls (segmented cluster) */}
                  <div className="flex items-center gap-0.5 bg-[var(--fill)] rounded-[10px] p-[2px] sm:p-[3px] mr-1 sm:mr-2 shadow-[inset_0_1px_2px_rgba(0,0,0,0.06)]">
                    <button
                      type="button"
                      onClick={handleModalZoomOut}
                      disabled={modalZoom <= 0.5}
                      title="Zoom Out"
                      aria-label="Zoom Out"
                      className="bw-touch-target w-6 h-6 sm:w-7 sm:h-8 rounded-[9px] hover:bg-[var(--fill-hover)] disabled:opacity-40 disabled:hover:bg-transparent text-[var(--text-1)] flex items-center justify-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.92] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50"
                    >
                      <Icon name="minus" size={13} />
                    </button>
                    <span
                      data-testid="blueprint-modal-zoom-value"
                      className="font-mono text-[11px] sm:text-[12px] text-[var(--text-1)] tabular-nums min-w-[34px] sm:min-w-[40px] text-center font-semibold select-none"
                    >
                      {Math.round(modalZoom * 100)}%
                    </span>
                    <button
                      type="button"
                      onClick={handleModalZoomIn}
                      disabled={modalZoom >= 3.5}
                      title="Zoom In"
                      aria-label="Zoom In"
                      className="bw-touch-target w-6 h-6 sm:w-7 sm:h-8 rounded-[9px] hover:bg-[var(--fill-hover)] disabled:opacity-40 disabled:hover:bg-transparent text-[var(--text-1)] flex items-center justify-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.92] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50"
                    >
                      <Icon name="plus" size={13} />
                    </button>
                    <button
                      type="button"
                      onClick={handleModalReset}
                      title="Reset to Full Sheet"
                      aria-label="Reset view to full sheet"
                      className="bw-touch-target w-6 h-6 sm:w-7 sm:h-8 rounded-[5px] sm:rounded-[6px] hover:bg-[var(--fill-hover)] text-[var(--text-1)] flex items-center justify-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.92] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50"
                    >
                      <Icon name="refresh" size={13} />
                    </button>
                  </div>

                  {/* Export Dossier (PDF) Button in Modal */}
                  <button
                    type="button"
                    onClick={handleExportPdf}
                    disabled={isExportingPdf || isStale}
                    title={
                      isStale
                        ? 'Parameters changed — regenerate blueprint before exporting.'
                        : 'Export Multi-Page Architectural PDF Dossier'
                    }
                    className={`h-7 sm:h-8 px-2 sm:px-3 rounded-[8px] sm:rounded-[9px] text-[11px] sm:text-[12px] font-semibold flex items-center gap-1 sm:gap-1.5 transition-colors duration-150 ease-out mr-1 sm:mr-2 select-none ${isStale
                        ? 'opacity-40 cursor-not-allowed bg-[var(--fill)] text-[var(--text-3)] border border-[var(--hairline)]'
                        : 'bg-red-500/10 hover:bg-red-500/20 active:bg-red-500/25 text-red-800 dark:text-red-200 border border-red-500/25 shadow-[inset_0_1px_0_rgba(255,255,255,0.15),0_1px_2px_rgba(220,38,38,0.15)] cursor-pointer active:scale-[0.97] disabled:opacity-50 disabled:cursor-not-allowed disabled:active:scale-100'
                      }`}
                  >
                    {isExportingPdf ? (
                      <>
                        <Icon name="loader" size={13} className="animate-spin text-red-500" />
                        <span className="whitespace-nowrap hidden sm:inline">Exporting PDF...</span>
                        <span className="whitespace-nowrap inline sm:hidden">...</span>
                      </>
                    ) : (
                      <>
                        <Icon name="file-text" size={13} />
                        <span className="whitespace-nowrap hidden sm:inline">Export Dossier (PDF)</span>
                        <span className="whitespace-nowrap inline sm:hidden">PDF</span>
                      </>
                    )}
                  </button>

                  {/* Export SVG Button */}
                  <button
                    type="button"
                    data-testid="blueprint-export-svg"
                    onClick={handleDownloadSvg}
                    disabled={isStale}
                    title={
                      isStale
                        ? 'Parameters changed — regenerate blueprint before exporting.'
                        : 'Export SVG'
                    }
                    className={`h-7 sm:h-8 px-2.5 sm:px-3.5 rounded-[8px] sm:rounded-[9px] text-[11px] sm:text-[12px] font-semibold flex items-center gap-1 sm:gap-1.5 transition-colors duration-150 ease-out select-none mr-1 sm:mr-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/60 ${isStale
                        ? 'opacity-40 cursor-not-allowed bg-[var(--fill)] text-[var(--text-3)] border border-[var(--hairline)]'
                        : 'bg-[var(--accent)] text-[var(--accent-fg)] hover:bg-[var(--accent-hover)] active:bg-[var(--accent-press)] active:scale-[0.97] cursor-pointer shadow-[0_1px_3px_rgba(0,113,227,0.35)]'
                      }`}
                  >
                    <Icon name="download" size={13} />
                    <span className="whitespace-nowrap hidden sm:inline">Export SVG</span>
                    <span className="whitespace-nowrap inline sm:hidden">SVG</span>
                  </button>

                  {/* Close Button on Desktop */}
                  <button
                    type="button"
                    onClick={() => setIsModalOpen(false)}
                    data-blueprint-modal-close
                    className="hidden sm:flex w-8 h-8 rounded-[9px] bg-[var(--fill)] hover:bg-[var(--fill-hover)] text-[var(--text-2)] hover:text-[var(--text-1)] items-center justify-center transition-colors duration-150 ease-out cursor-pointer active:scale-[0.92] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50"
                    aria-label="Close modal"
                  >
                    <Icon name="x" size={16} />
                  </button>
                </div>
              </div>

              {/* Modal Storey Switcher Tabs */}
              {renderFloorSwitcher(true)}

              {/* Modal framing: same sheet, same modes, no reveal replay */}
              <div className="flex items-center justify-between gap-2 px-3 sm:px-5 py-1.5 border-b border-[var(--hairline)] bg-[var(--fill)]/20">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="hidden sm:inline text-[10px] font-semibold uppercase tracking-wider text-[var(--text-3)] select-none">
                    Framing
                  </span>
                  {renderViewModeSwitcher(true)}
                </div>
                <span
                  data-testid="blueprint-modal-view-mode-status"
                  aria-live="polite"
                  title={viewModeHint}
                  className="hidden sm:inline text-[10px] text-[var(--text-3)] truncate text-right select-none"
                >
                  {viewModeHint}
                </span>
              </div>

              {/* Modal Body Canvas */}
              <div
                ref={modalCanvasRef}
                role="region"
                data-testid="blueprint-modal-viewport"
                aria-label="Fullscreen blueprint viewport. Plus and minus zoom, 0 fits the sheet, arrow keys pan."
                tabIndex={0}
                onKeyDown={(e) => handleSheetKeyDown(e, true)}
                className="relative flex-1 w-full overflow-hidden select-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--accent)]/55"
                style={{ backgroundColor: 'var(--blueprint-bg)', touchAction: 'none' }}
                onMouseDown={handleModalMouseDown}
                onMouseMove={handleModalMouseMove}
                onMouseUp={handleModalMouseUp}
                onTouchStart={modalGestures.onTouchStart}
                onTouchMove={modalGestures.onTouchMove}
                onTouchEnd={modalGestures.onTouchEnd}
              >
                <div
                  className="w-full h-full flex items-center justify-center p-8 transition-transform will-change-transform"
                  style={{
                    transform: `translate(${modalPan.x}px, ${modalPan.y}px) scale(${modalZoom})`,
                    transformOrigin: 'top center',
                    transition: isModalPanning ? 'none' : 'transform 0.15s ease-out',
                    cursor: isModalPanning ? 'grabbing' : 'grab',
                  }}
                >
                  <div
                    ref={modalSheetRef}
                    data-testid="blueprint-sheet-modal"
                    className="relative flex items-center justify-center w-full h-full drop-shadow-xl"
                    dangerouslySetInnerHTML={{ __html: modalSvg }}
                  />
                </div>
              </div>

              {/* Modal Footer Legend */}
              {viewTab === 'site' && effectiveSitePlan ? (
                <div className="flex flex-col gap-1.5 p-3 border-t border-[var(--hairline)] bg-[var(--fill)]/20 text-[11px]">
                  {effectiveSitePlan.drawing_status_stamp && (
                    <div className="font-mono text-red-600 dark:text-red-400 font-semibold truncate flex items-center gap-1.5">
                      <span className="px-1.5 py-0.5 rounded bg-red-600 text-white text-[9px] font-bold tracking-wider uppercase">
                        STAMP
                      </span>
                      <span>{effectiveSitePlan.drawing_status_stamp}</span>
                    </div>
                  )}
                  {effectiveSitePlan.derivation_text && (
                    <div className="font-mono text-[var(--text-2)] truncate">
                      {effectiveSitePlan.derivation_text}
                    </div>
                  )}
                </div>
              ) : currentPlacements.length > 0 && (
                <div
                  data-testid="blueprint-modal-legend"
                  className="flex flex-wrap items-center gap-2 p-3 border-t border-[var(--hairline)] bg-[var(--fill)]/20 max-h-[22vh] overflow-y-auto overscroll-contain"
                >
                  <div className="flex items-center gap-1 mr-1">
                    <span className="text-[11px] font-semibold text-[var(--text-3)] uppercase tracking-wider">
                      {currentFloor ? `${currentFloor.floor_name} Zones:` : 'Spatial Allocations:'}
                    </span>
                    {currentFloor && (
                      <span className="text-[10px] text-[var(--text-3)] font-mono">
                        ({currentFloor.rooms.length} spaces)
                      </span>
                    )}
                  </div>
                  {roomChips.map((chip, pIdx) => (
                    <button
                      type="button"
                      key={`modal-legend-${chip.roomId}-${pIdx}`}
                      data-testid={`modal-room-chip-${chip.roomId}`}
                      aria-pressed={activeRoomId === chip.roomId}
                      onClick={() => {
                        onClearValidationHighlight?.();
                        setSelectedRoomId((current) => (current === chip.roomId ? null : chip.roomId));
                      }}
                      className={`flex items-center gap-1.5 px-2.5 py-1 rounded-[5px] text-[12px] font-medium whitespace-nowrap select-none border cursor-pointer transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/50 ${activeRoomId === chip.roomId ? 'ring-2 ring-[var(--accent)]/60 border-[var(--accent)]/60' : ''
                        } ${chip.isCore
                          ? 'bg-[var(--accent-tint)] border-[var(--accent)]/30 text-[var(--accent-ink)]'
                          : chip.isTerraceBand
                            ? 'bg-[var(--surface-secondary)] border-[var(--hairline)] text-[var(--text-1)]'
                            : 'bg-[var(--fill)] border-[var(--hairline)] text-[var(--text-1)]'
                        }`}
                    >
                      <span
                        className="w-2 h-2 rounded-full shrink-0"
                        style={{ backgroundColor: chip.chipDotColor }}
                      />
                      <span className="text-[11px] font-mono font-semibold">[{pIdx + 1}]</span>
                      <span className="text-[12px] font-medium">{chip.chipLabel}</span>
                      {chip.areaSqm !== undefined && (
                        <span className="text-[11px] font-mono">{chip.areaSqm.toFixed(1)}m²</span>
                      )}
                      <span className="text-[11px] text-[var(--text-3)] font-normal">({chip.chipZone})</span>
                      {chip.isCore && (
                        <span className="text-[9px] px-1 py-0.2 rounded-[3px] font-bold uppercase bg-[var(--accent)]/15 text-[var(--accent-ink)] tracking-wider">
                          Core
                        </span>
                      )}
                      {chip.isTerraceBand && (
                        <span className="text-[9px] px-1.5 py-0.2 rounded-[3px] font-bold uppercase bg-[var(--fill)] text-[var(--text-2)] tracking-wider">
                          TERRACE / Non-Carpet
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>,
          document.body
        )}
    </div>
  );
};

