import { createContext, useContext, useMemo } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { createCategory } from '../api/client';
import type { CategoryGroup, CreatedCategory } from '../api/client';

/** YNAB's own groups, which hold no ordinary spending categories (the server refuses them too). */
export const INTERNAL_GROUPS = new Set(['Internal Master Category', 'Credit Card Payments', 'Hidden Categories']);

export interface CategoryCreation {
  /** Create the category in YNAB (or get the existing one with that name) and add it to every picker. */
  create: (name: string, groupId: string) => Promise<CreatedCategory>;
  /** The group last used for a new category in this budget, if it can still take one. */
  lastGroupId: () => string | null;
}

export const CategoryCreationContext = createContext<CategoryCreation | null>(null);

/** Category creation for pickers inside the provider; null where categories cannot be created. */
export const useCategoryCreation = () => useContext(CategoryCreationContext);

const lastGroupKey = (planId: string) => `ynab-flow:new-category-group:${planId}`;

/** The provider value for the selected budget: creates through the API and updates the shared category list. */
export function useCategoryCreator(planId: string): CategoryCreation | null {
  const queryClient = useQueryClient();
  return useMemo(() => {
    if (!planId) return null;
    const key = ['categories', planId];
    return {
      create: async (name, groupId) => {
        const created = await createCategory(planId, name, groupId);
        queryClient.setQueryData<CategoryGroup[]>(key, (groups) => groups?.map((g) =>
          g.id !== created.group_id || g.categories.some((c) => c.id === created.id) ? g
            : { ...g, categories: [...g.categories, { id: created.id, name: created.name }] }));
        queryClient.invalidateQueries({ queryKey: key });
        try { localStorage.setItem(lastGroupKey(planId), groupId); } catch { /* the first group is used next time */ }
        return created;
      },
      lastGroupId: () => {
        try { return localStorage.getItem(lastGroupKey(planId)); } catch { return null; }
      },
    };
  }, [planId, queryClient]);
}
