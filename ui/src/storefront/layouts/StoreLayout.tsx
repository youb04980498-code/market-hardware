// Store shell adapted from ecommerce-react StoreLayout/Navbar/Footer, using one Market router/session.
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { ShoppingBag, UserRound, ArrowUpRight } from "lucide-react";
import { useCart } from "../cart";
import { useAuth, isStaff } from "../../auth/session";
import { useTranslation } from "react-i18next";
import { ThemeToggle } from "../../shared/theme";
export default function StoreLayout() {
  const count = useCart((s) => s.items.reduce((n, i) => n + i.quantity, 0));
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const { t } = useTranslation();
  return (
    <>
      <a className="skip" href="#main">
        Aller au contenu
      </a>
      <header className="store-header">
        <Link className="brand" to="/">
          <span className="brand-mark" aria-hidden="true">
            <span />
          </span>
          <span>
            market<span className="brand-light">hardware</span>
          </span>
        </Link>
        <nav className="main-nav" aria-label="Navigation principale">
          <NavLink to="/" end>
            Accueil
          </NavLink>
          <NavLink to="/shop">{t("shop")}</NavLink>
          <NavLink to="/pc-builder">PC Builder</NavLink>
          {isStaff(user) && <NavLink to="/admin">Administration</NavLink>}
        </nav>
        <div className="header-actions">
          <ThemeToggle />
          <Link to="/account" className="icon-link">
            <UserRound size={18} />
            <span>{user ? user.first_name : t("account")}</span>
          </Link>
          <Link to="/cart" className="icon-link cart-link">
            <ShoppingBag size={18} />
            <span>
              {t("cart")} ({count})
            </span>
          </Link>
          {user && (
            <button
              className="text-button"
              onClick={() =>
                void logout()
                  .catch(() => {})
                  .finally(() => navigate("/login"))
              }
            >
              Déconnexion
            </button>
          )}
        </div>
      </header>
      <main id="main" tabIndex={-1}>
        <Outlet />
      </main>
      <footer className="footer">
        <Link className="brand" to="/">
          market<span className="brand-light">hardware</span>
        </Link>
        <p>Les bons composants. Vos propres choix.</p>
        <div>
          <Link to="/shop">
            Catalogue <ArrowUpRight size={14} />
          </Link>
          <Link to="/pc-builder">PC Builder</Link>
          <a href="/licenses/ecommerce-react.txt">Licences</a>
        </div>
        <small>
          Projet étudiant EFREI · Paiements simulés, aucun prélèvement bancaire
          réel.
        </small>
      </footer>
    </>
  );
}
