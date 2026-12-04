// PROVISIONAL: routes the app needs that the backend does not serve yet (/children). The paths
// and shapes here are placeholders. When the routes exist, run `npm run gen:api`, move client.ts
// and fake.ts to the types in schema.ts, and delete this file. (The mic check and listen routes
// are served since ASM-9: their types come from schema.ts.)

/** POST /children */
export type NewChild = {
  display_name: string;
  birth_date: string; // YYYY-MM-DD
  grade: number;
  consent_audio: boolean;
};

/** GET /children and the reply to POST /children */
export type Child = NewChild & { id: number };

/** GET /children/{child_id}: has_assessment is true once an assessment has finished. */
export type ChildDetail = Child & { has_assessment: boolean };
