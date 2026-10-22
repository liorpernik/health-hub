import { useEffect, useState } from "react";

export default function App() {
  const [msg, setMsg] = useState("...");
  useEffect(() => {
    fetch("/api/hello").then(r => r.json()).then(d => setMsg(d.message));
  }, []);
  return <main><h1>Today</h1><p>{msg}</p></main>;
}