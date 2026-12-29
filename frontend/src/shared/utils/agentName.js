// The assistant is called after its user's role on the team chart, such as "PM Agent".
const SHORT = { "Team Lead": "TL", Member: "Employee" };

export const agentName = (role) => `${SHORT[role] || role || "Work"} Agent`;
