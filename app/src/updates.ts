// The app's update state, shared by the sidebar pill and Settings → Updates.
import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText, onUpdate, type UpdateFound, type UpdateInfo } from "./backend";

export type UpdateStage = "idle" | "checking" | "latest" | "available" | "downloading" | "ready" | "installing" | "error";
export type Updates = {
  info: UpdateInfo | null;
  stage: UpdateStage;
  found: UpdateFound | null;
  got: number;
  total: number | null;
  error: string | null;
  check: () => Promise<void>;
  download: () => Promise<void>;
  install: () => Promise<void>;
  setAuto: (on: boolean) => Promise<void>;
  dismissUpdated: () => void;
};

const SIX_HOURS = 6 * 60 * 60 * 1000;

export function useUpdates(): Updates {
  const [info, setInfo] = useState<UpdateInfo | null>(null);
  const [stage, setStage] = useState<UpdateStage>("idle");
  const [found, setFound] = useState<UpdateFound | null>(null);
  const [got, setGot] = useState(0);
  const [total, setTotal] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stageRef = useRef(stage);
  stageRef.current = stage;

  const reloadInfo = useCallback(() => api.updateInfo().then(setInfo).catch(() => undefined), []);

  const run = useCallback(
    async (quiet: boolean) => {
      // Never interrupt a download or an install with a check.
      if (["checking", "downloading", "installing"].includes(stageRef.current)) return;
      const before = stageRef.current;
      if (!quiet) {
        setStage("checking");
        setError(null);
      }
      try {
        const f = await api.checkUpdate(quiet);
        setFound(f);
        setStage(f ? (f.ready ? "ready" : "available") : quiet && before === "idle" ? "idle" : "latest");
      } catch (e) {
        if (quiet) setStage(before);
        else {
          setStage("error");
          setError(errorText(e));
        }
      } finally {
        reloadInfo();
      }
    },
    [reloadInfo],
  );

  useEffect(() => {
    let timer: number | undefined;
    api
      .updateInfo()
      .then((i) => {
        setInfo(i);
        if (i.available) {
          setFound(i.available);
          setStage(i.available.ready ? "ready" : "available");
        }
        if (i.auto_check) {
          run(true);
          timer = window.setInterval(() => run(true), SIX_HOURS);
        }
      })
      .catch(() => undefined);
    const un = onUpdate((e) => {
      if (e.stage === "downloading") {
        setGot(e.got);
        setTotal(e.total);
      } else if (e.stage === "ready") setStage("ready");
    });
    return () => {
      if (timer) window.clearInterval(timer);
      un.then((f) => f());
    };
  }, [run]);

  const download = async () => {
    setStage("downloading");
    setGot(0);
    setTotal(null);
    setError(null);
    try {
      await api.downloadUpdate();
      setStage("ready");
    } catch (e) {
      setStage("error");
      setError(errorText(e));
    }
  };

  const install = async () => {
    setStage("installing");
    setError(null);
    try {
      await api.installUpdate(); // on success the app closes and the installer takes over
    } catch (e) {
      setStage("ready");
      setError(errorText(e));
    }
  };

  const setAuto = async (on: boolean) => {
    await api.setAutoCheck(on);
    await reloadInfo();
  };

  const dismissUpdated = () => {
    api.dismissUpdated().then(reloadInfo);
  };

  return { info, stage, found, got, total, error, check: () => run(false), download, install, setAuto, dismissUpdated };
}
