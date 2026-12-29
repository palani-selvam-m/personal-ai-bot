// A link to one of our pages: a normal link for a new tab, but without a reload otherwise.
export default function PageLink({ to, go, children, ...rest }) {
  function click(event) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
    event.preventDefault();
    go(to);
  }
  return <a href={`/${to}`} onClick={click} {...rest}>{children}</a>;
}
