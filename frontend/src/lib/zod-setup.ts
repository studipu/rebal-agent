/* zod 가 속도를 위해 eval(new Function)을 쓸 수 있는지 시험하지 않게 한다.
   서버 보안 규칙(CSP script-src 'self')이 eval 을 막아 브라우저에 위반 기록이 남기 때문.
   다른 파일이 zod 스키마를 만들기 전에 실행되어야 해서 main.tsx 의 맨 처음에 불러온다. */
import { z } from "zod";

z.config({ jitless: true });
