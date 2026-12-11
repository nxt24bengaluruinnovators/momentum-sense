// What each counter-move is, in words a marketer new to the playbook can read in one go.
// The playbook's own description (data/reference/actions/action_library.json) is written as shorthand
// ("In-app hero, WhatsApp and organic social featuring a menu item"); this says the same thing in full sentences.
// Keyed by the playbook's action id; a counter-move not listed here falls back to the playbook's wording.
export const WHAT_IT_IS = {
  A00: 'We do nothing for customers. The offer is recorded and looked at again on a set date.',
  A01: 'Members earn double or triple loyalty points on their visits for a few days. For example, double points until Sunday for members who have been visiting less.',
  A02: 'Members get a free extra with any handcrafted drink, such as an extra shot, oat milk, syrup or cold foam. For example, free cold foam this weekend.',
  A03: 'A drink and a snack sold together at one fixed price. For example, a Gingerbread Latte and a Bun Maska for ₹299.',
  A04: 'Members who have stopped visiting get 300 bonus points after their next visit, to bring them back.',
  A05: 'Customers who show they belong to another coffee chain’s loyalty programme get 1,500 bonus points from us, to win them over.',
  A06: 'Members earn double points during a three-hour slot, in the morning or the evening. For example, double points from 7 to 10 am on Fridays.',
  A07: 'We promote one of our own menu items, with no discount. The item gets the main banner at the top of our app, a WhatsApp message to members, and posts on our social accounts. For example, featuring the Gingerbread Latte for five days.',
  A08: 'We pay for ads on social media and maps, shown only to people in chosen areas. For example, ads around six new competitor stores in Chennai.',
  A09: 'When there is an official weather alert (cold wave, fog, cyclone, heavy rain), members in the affected areas get extra points on hot drinks and a nudge to order ahead.',
  A10: 'Customers can round up their bill as a donation to a charity, and we match what members give in loyalty points.',
  A11: 'A challenge: members who visit a set number of times in 14 days earn bonus points. For example, 5 visits in 14 days for 300 points.',
  A12: 'A message in our app and on our social accounts reminding members of our quality and the perks they already have. No discount, and nothing said about prices.',
  A13: 'A plain factual notice to customers about opening hours, availability, app problems or closures, with what to do instead.',
  A14: 'Customers who buy e-gift vouchers get bonus points or extra voucher value. For example, 500 bonus points on ₹2,000 of vouchers.',
  A15: 'Lower or free delivery fees on a delivery partner’s app, with our stores shown more prominently there. For example, zero delivery fee on ZoomEats for the weekend.',
  A16: 'A joint perk with a partner brand, such as a streaming, music, bank or fitness company.',
  A17: 'We send nothing to customers. The matter is passed to the right team (Brand, Comms, Security, HR or Legal) to handle.',
};

export const whatItIs = (action) => (action ? WHAT_IT_IS[action.action_id] || action.description || '' : '');
