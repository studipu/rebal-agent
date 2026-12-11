/* 알림(토스트) 함수를 나눠 주는 통로. 보여 주는 쪽은 common.tsx 의 ToastProvider */
import { createContext, useContext } from "react";

export const ToastCtx = createContext<(msg: string) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
