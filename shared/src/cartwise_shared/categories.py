"""Which categories a shopper sees in lists, such as the menu, the home page and autocomplete.

This is the one place for the rule. listedCategories in storefront/src/lib/categories.ts follows it
in TypeScript, and its test reads this file, so it fails when the two differ. The pages of other
categories still open.
"""

# Smaller categories are mostly leftovers of old promotions. Includes the products of all
# categories below.
MIN_LISTED_PRODUCTS = 20
# Names that mean nothing to a shopper.
HIDDEN_CATEGORY_NAMES = ("Persona Template", "B2B")
